import { useQueryClient, type QueryClient, type QueryKey } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import type { AppStatus, DashboardData, HealthSnapshot, ItemSummary, QueueList, RequestDetail } from "../api";

export type LiveState = "connecting" | "live" | "reconnecting";

const LiveContext = createContext<LiveState>("connecting");

export function useLiveState(): LiveState {
  return useContext(LiveContext);
}

type ItemEvent = Partial<ItemSummary> & { id: number; deleted?: boolean };

/** Patch a batch of live items into cached lists in one pass per cache entry.
 *  Returns the ids whose state changed (or that were deleted / not cached yet). */
function patchItems(qc: QueryClient, evs: Map<number, ItemEvent>): { changed: ItemEvent[] } {
  const seen = new Set<number>();
  const changedIds = new Set<number>();
  const merge = (it: ItemSummary): ItemSummary => {
    const ev = evs.get(it.id);
    if (!ev) return it;
    seen.add(it.id);
    if (ev.state !== undefined && ev.state !== it.state) changedIds.add(it.id);
    return { ...it, ...ev } as ItemSummary;
  };
  const touches = (items: ItemSummary[]) => items.some((it) => evs.has(it.id));
  qc.setQueriesData<QueueList>({ queryKey: ["queue"] }, (old) =>
    old && touches(old.items) ? { ...old, items: old.items.map(merge) } : old,
  );
  qc.setQueriesData<RequestDetail>({ queryKey: ["request"] }, (old) =>
    old && Array.isArray(old.items) && touches(old.items) ? { ...old, items: old.items.map(merge) } : old,
  );
  qc.setQueryData<DashboardData>(["dashboard"], (old) => {
    if (!old || !old.live.some((l) => evs.get(l.id)?.progress !== undefined)) return old;
    return {
      ...old,
      live: old.live.map((l) => {
        const ev = evs.get(l.id);
        return ev?.progress !== undefined ? { ...l, progress: (ev.progress ?? 0) / 100 } : l;
      }),
    };
  });
  // the open item drawer shows live progress too
  for (const ev of evs.values()) {
    if (ev.deleted) continue;
    qc.setQueryData<ItemSummary>(["item", ev.id], (old) => {
      if (!old) return old;
      if (ev.state !== undefined && ev.state !== old.state) changedIds.add(ev.id);
      return { ...old, ...ev };
    });
  }
  const changed = [...evs.values()].filter(
    (ev) => ev.deleted || changedIds.has(ev.id) || (!seen.has(ev.id) && ev.state !== undefined && ev.state !== "downloading"),
  );
  return { changed };
}

// How often live updates are applied / refetches are allowed. Long playlists emit many events per
// second; applying each one individually re-rendered every table on every event.
const PATCH_MS = 750;
const REFETCH_MS = 2000;

export function EventsProvider({ children, enabled }: { children: ReactNode; enabled: boolean }) {
  const qc = useQueryClient();
  const [state, setState] = useState<LiveState>("connecting");
  const pending = useRef<Set<string>>(new Set());
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const items = useRef<Map<number, ItemEvent>>(new Map());
  const itemTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (!enabled) return;
    let es: EventSource | null = null;
    let retry = 0;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let connectedOnce = false;
    let stopped = false;

    const flush = () => {
      const keys = Array.from(pending.current);
      pending.current.clear();
      timer.current = null;
      for (const k of keys) qc.invalidateQueries({ queryKey: JSON.parse(k) as QueryKey });
    };
    const schedule = (...keys: QueryKey[]) => {
      for (const k of keys) pending.current.add(JSON.stringify(k));
      if (!timer.current) timer.current = setTimeout(flush, REFETCH_MS);
    };
    const flushItems = () => {
      itemTimer.current = null;
      const batch = items.current;
      items.current = new Map();
      if (!batch.size) return;
      const { changed } = patchItems(qc, batch);
      if (!changed.length) return;
      // state changes move counts/lists around: refetch the cheap lists, and the library-bound
      // views (Spotify pages, search, library) only when something actually finished or vanished
      schedule(["queue"], ["requests"], ["request"], ["approvals"], ["wanted"], ["status"], ["dashboard"]);
      for (const ev of changed) schedule(["item", ev.id]);
      if (changed.some((ev) => ev.deleted || ev.state === "completed"))
        schedule(["spotify"], ["library"], ["search"]);
    };

    const connect = () => {
      if (stopped) return;
      es = new EventSource("/api/events", { withCredentials: true });
      es.addEventListener("hello", (e) => {
        retry = 0;
        setState("live");
        try {
          const msg = JSON.parse((e as MessageEvent).data) as { data: HealthSnapshot };
          qc.setQueryData<AppStatus>(["status"], (old) => (old ? { ...old, health: msg.data } : old));
        } catch {
          /* ignore malformed hello */
        }
        if (connectedOnce) qc.invalidateQueries();
        connectedOnce = true;
      });
      es.addEventListener("item", (e) => {
        let ev: ItemEvent | null = null;
        try {
          ev = (JSON.parse((e as MessageEvent).data) as { data: ItemEvent }).data;
        } catch {
          return;
        }
        if (!ev) return;
        const prev = items.current.get(ev.id);
        items.current.set(ev.id, prev ? { ...prev, ...ev } : ev);
        if (!itemTimer.current) itemTimer.current = setTimeout(flushItems, PATCH_MS);
      });
      es.addEventListener("request", () => schedule(["queue"], ["requests"], ["request"], ["status"], ["dashboard"]));
      es.addEventListener("health", (e) => {
        try {
          const msg = JSON.parse((e as MessageEvent).data) as { data: HealthSnapshot };
          qc.setQueryData<AppStatus>(["status"], (old) => (old ? { ...old, health: msg.data } : old));
        } catch {
          /* fall through to refetch */
        }
        schedule(["status"], ["dashboard"]);
      });
      es.addEventListener("task", () => schedule(["tasks"], ["lyrics-upgrade"], ["library"], ["dashboard"], ["discover"]));
      es.addEventListener("scan", () => schedule(["status"], ["tasks"]));
      es.onerror = () => {
        es?.close();
        es = null;
        setState("reconnecting");
        const delay = Math.min(30000, 1000 * 2 ** Math.min(retry, 5));
        retry++;
        reconnectTimer = setTimeout(connect, delay);
      };
    };
    connect();
    return () => {
      stopped = true;
      es?.close();
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (timer.current) clearTimeout(timer.current);
      if (itemTimer.current) clearTimeout(itemTimer.current);
      timer.current = itemTimer.current = null;
    };
  }, [enabled, qc]);

  return <LiveContext.Provider value={state}>{children}</LiveContext.Provider>;
}

import { useQueryClient, type QueryClient, type QueryKey } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import type { AppStatus, DashboardData, HealthSnapshot, ItemSummary, QueueList, RequestDetail } from "../api";

export type LiveState = "connecting" | "live" | "reconnecting";

const LiveContext = createContext<LiveState>("connecting");

export function useLiveState(): LiveState {
  return useContext(LiveContext);
}

type ItemEvent = Partial<ItemSummary> & { id: number; deleted?: boolean };

/** Patch a live item into cached lists. Returns true if every cached copy had the same state (progress-only update). */
function patchItem(qc: QueryClient, ev: ItemEvent): boolean {
  let sawCopy = false;
  let progressOnly = true;
  const merge = (it: ItemSummary): ItemSummary => {
    if (it.id !== ev.id) return it;
    sawCopy = true;
    if (ev.state !== undefined && ev.state !== it.state) progressOnly = false;
    return { ...it, ...ev } as ItemSummary;
  };
  qc.setQueriesData<QueueList>({ queryKey: ["queue"] }, (old) =>
    old ? { ...old, items: old.items.map(merge) } : old,
  );
  qc.setQueriesData<RequestDetail>({ queryKey: ["request"] }, (old) =>
    old && Array.isArray(old.items) ? { ...old, items: old.items.map(merge) } : old,
  );
  if (ev.progress !== undefined) {
    qc.setQueryData<DashboardData>(["dashboard"], (old) =>
      old ? { ...old, live: old.live.map((l) => (l.id === ev.id ? { ...l, progress: (ev.progress ?? 0) / 100 } : l)) } : old,
    );
  }
  return sawCopy && progressOnly && !ev.deleted;
}

export function EventsProvider({ children, enabled }: { children: ReactNode; enabled: boolean }) {
  const qc = useQueryClient();
  const [state, setState] = useState<LiveState>("connecting");
  const pending = useRef<Set<string>>(new Set());
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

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
      if (!timer.current) timer.current = setTimeout(flush, 300);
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
        const onlyProgress = patchItem(qc, ev);
        if (onlyProgress) {
          schedule(["item", ev.id]);
          return;
        }
        schedule(["queue"], ["requests"], ["request"], ["item", ev.id], ["approvals"], ["wanted"], ["status"], ["spotify"], ["library"], ["search"], ["dashboard"]);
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
    };
  }, [enabled, qc]);

  return <LiveContext.Provider value={state}>{children}</LiveContext.Provider>;
}

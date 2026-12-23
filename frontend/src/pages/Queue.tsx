import { Button } from "@heroui/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, FolderOpen, RotateCcw, Trash2 } from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ALL_STATES, api, type ItemState, type RequestSummary } from "../api";
import { ItemDrawer, ItemTable } from "../components/items";
import { GlassCard } from "../components/glass";
import { useToast } from "../components/toast";
import {
  ConfirmButton,
  Cover,
  EmptyState,
  ErrorBox,
  CheckboxField,
  SearchInput,
  PageHeader,
  PageLoader,
  Pager,
  ProgressBar,
  Badge,
  STATE_STYLES,
  Spinner,
  Tabs,
} from "../components/ui";
import { useDebounced } from "../lib/hooks";
import { relativeTime } from "../lib/format";

type View = "requests" | "items";

export function QueuePage() {
  const [params, setParams] = useSearchParams();
  const view: View = params.get("view") === "items" ? "items" : "requests";
  const itemParam = params.get("item");
  const openItem = itemParam ? Number(itemParam) : null;
  const setParam = useCallback(
    (k: string, v: string | null) =>
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (v === null) next.delete(k);
          else next.set(k, v);
          return next;
        },
        { replace: true },
      ),
    [setParams],
  );
  const openItemFn = useCallback((id: number) => setParam("item", String(id)), [setParam]);
  const qc = useQueryClient();
  const toast = useToast();
  const status = useQuery({ queryKey: ["status"], queryFn: api.status });
  const clear = useMutation({
    mutationFn: () => api.clearQueue(["completed"]),
    onSuccess: (r) => {
      toast.success(`Removed ${r.removed} completed item(s) from the queue`);
      for (const k of ["queue", "requests", "request", "status"]) qc.invalidateQueries({ queryKey: [k] });
    },
    onError: (e) => toast.error(e),
  });
  const counts = status.data?.counts ?? {};
  return (
    <div>
      <PageHeader
        title="Queue"
        subtitle={
          <div className="flex flex-wrap gap-1.5 mt-1">
            {ALL_STATES.filter((s) => counts[s]).map((s) => (
              <Badge key={s} tone={STATE_STYLES[s].tone}>
                {STATE_STYLES[s].label}: {counts[s]}
              </Badge>
            ))}
          </div>
        }
        actions={
          <ConfirmButton confirmLabel="Clear completed?" onConfirm={() => clear.mutate()} disabled={!counts.completed}>
            <Trash2 className="h-4 w-4" /> Clear completed
          </ConfirmButton>
        }
      />
      <Tabs
        tabs={[
          { key: "requests", label: "By request" },
          { key: "items", label: "All tracks" },
        ]}
        value={view}
        onChange={(v) => setParam("view", v === "requests" ? null : v)}
      />
      {view === "requests" ? (
        <RequestsView openRequest={params.get("request")} onOpenItem={openItemFn} />
      ) : (
        <ItemsView onOpenItem={openItemFn} />
      )}
      <ItemDrawer itemId={openItem} onClose={() => setParam("item", null)} />
    </div>
  );
}

function RequestsView({ openRequest, onOpenItem }: { openRequest: string | null; onOpenItem: (id: number) => void }) {
  const [offset, setOffset] = useState(0);
  const [activeOnly, setActiveOnly] = useState(false);
  const limit = 25;
  const q = useQuery({
    queryKey: ["requests", { offset, activeOnly }],
    queryFn: () => api.requests({ limit, offset, active_only: activeOnly }),
  });
  if (q.isLoading) return <PageLoader />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  return (
    <div className="space-y-3">
      <CheckboxField checked={activeOnly} onChange={setActiveOnly} label="Only requests with unfinished tracks" />
      {q.data.requests.length === 0 ? (
        <EmptyState title="Nothing queued yet">
          Search for an album, playlist or artist and queue it.
        </EmptyState>
      ) : (
        q.data.requests.map((r) => (
          <RequestCard key={r.id} req={r} defaultOpen={openRequest === String(r.id)} onOpenItem={onOpenItem} />
        ))
      )}
      <Pager total={q.data.total} limit={limit} offset={offset} onChange={setOffset} />
    </div>
  );
}

function RequestCard({
  req,
  defaultOpen,
  onOpenItem,
}: {
  req: RequestSummary;
  defaultOpen: boolean;
  onOpenItem: (id: number) => void;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const qc = useQueryClient();
  const toast = useToast();
  const detail = useQuery({ queryKey: ["request", req.id], queryFn: () => api.requestDetail(req.id), enabled: open });
  const invalidate = () => {
    for (const k of ["queue", "requests", "request", "status"]) qc.invalidateQueries({ queryKey: [k] });
  };
  const del = useMutation({
    mutationFn: () => api.deleteRequest(req.id),
    onSuccess: (r) => {
      toast.success(`Request removed${r.cancelled ? ` (${r.cancelled} track(s) cancelled)` : ""}`);
      invalidate();
    },
    onError: (e) => toast.error(e),
  });
  const retry = useMutation({
    mutationFn: () => api.retryFailed(req.id),
    onSuccess: (r) => {
      toast.success(`Retrying ${r.retried} failed track(s)`);
      invalidate();
    },
    onError: (e) => toast.error(e),
  });
  const pct = req.total ? (req.done / req.total) * 100 : 0;
  const kindLabel = { track: "Track", album: "Album", playlist: "Playlist", artist: "Artist" }[req.kind];
  return (
    <GlassCard hover>
      <div className="flex items-center gap-3 p-3 cursor-pointer" onClick={() => setOpen(!open)}>
        {open ? <ChevronDown className="h-4 w-4 text-muted" /> : <ChevronRight className="h-4 w-4 text-muted" />}
        <Cover url={req.image_url} size="h-12 w-12" />
        <div className="min-w-0 flex-1">
          <div className="text-foreground truncate">
            <span className="text-muted">{kindLabel}:</span> {req.title}{" "}
            <span className="text-muted">
              — {req.done}/{req.total} done
            </span>
          </div>
          <div className="text-xs text-muted truncate flex flex-wrap items-center gap-x-2">
            {req.subtitle && <span>{req.subtitle}</span>}
            <span>{relativeTime(req.created_at)}</span>
            {req.source === "monitor" && <span className="text-success">from monitored artist</span>}
            {req.destination_type === "playlist" && (
              <span className="flex items-center gap-1">
                <FolderOpen className="h-3 w-3" /> {req.playlist_folder}/{req.copy_into_folder && " (copy into folder)"}
              </span>
            )}
            {req.m3u8_name && <span>→ {req.m3u8_name}.m3u8</span>}
          </div>
          <div className="flex items-center gap-2 mt-1.5">
            <ProgressBar value={pct} className="max-w-xs" />
            <div className="flex flex-wrap gap-1">
              {(Object.entries(req.counts) as [ItemState, number][])
                .filter(([s]) => s !== "completed")
                .map(([s, n]) => (
                  <Badge key={s} tone={STATE_STYLES[s]?.tone}>
                    {STATE_STYLES[s]?.label ?? s} {n}
                  </Badge>
                ))}
            </div>
          </div>
        </div>
        <div className="flex gap-1" onClick={(e) => e.stopPropagation()}>
          {(req.counts.failed ?? 0) > 0 && (
            <Button variant="secondary" size="sm"  onPress={() => retry.mutate()} isDisabled={retry.isPending} aria-label="Retry failed tracks">
              <RotateCcw className="h-3.5 w-3.5" /> Retry failed
            </Button>
          )}
          <ConfirmButton
            confirmLabel="Remove request?"
            onConfirm={() => del.mutate()}
            title="Cancel unfinished tracks and remove this request (library files are kept)"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </ConfirmButton>
        </div>
      </div>
      {open && (
        <div className="border-t border-separator">
          {detail.isLoading ? (
            <div className="p-4">
              <Spinner />
            </div>
          ) : detail.error || !detail.data ? (
            <div className="p-4">
              <ErrorBox error={detail.error} />
            </div>
          ) : (
            <ItemTable items={detail.data.items} onOpen={onOpenItem} showAlbum={req.kind !== "album"} />
          )}
        </div>
      )}
    </GlassCard>
  );
}

function ItemsView({ onOpenItem }: { onOpenItem: (id: number) => void }) {
  const [states, setStates] = useState<Set<ItemState>>(new Set());
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const debounced = useDebounced(search, 300);
  const limit = 100;
  const qc = useQueryClient();
  const toast = useToast();
  const stateParam = useMemo(() => [...states].join(","), [states]);
  const q = useQuery({
    queryKey: ["queue", { stateParam, debounced, offset }],
    queryFn: () => api.queue({ state: stateParam || undefined, q: debounced || undefined, limit, offset }),
    placeholderData: (prev) => prev,
  });
  const bulk = useMutation({
    mutationFn: (action: "retry" | "cancel" | "watch" | "unwatch" | "remove") => api.bulk([...selected], action),
    onSuccess: (r) => {
      toast.success(`${r.done} updated${r.skipped ? `, ${r.skipped} skipped (not applicable)` : ""}`);
      setSelected(new Set());
      for (const k of ["queue", "requests", "request", "status", "wanted"]) qc.invalidateQueries({ queryKey: [k] });
    },
    onError: (e) => toast.error(e),
  });
  const toggleOne = useCallback(
    (id: number) =>
      setSelected((prev) => {
        const next = new Set(prev);
        if (next.has(id)) next.delete(id);
        else next.add(id);
        return next;
      }),
    [],
  );
  const toggleAll = useCallback((ids: number[]) => setSelected(new Set(ids)), []);
  const toggleState = (s: ItemState) => {
    const next = new Set(states);
    if (next.has(s)) next.delete(s);
    else next.add(s);
    setStates(next);
    setOffset(0);
  };
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <SearchInput
          label="Filter queue"
          className="w-full sm:w-72"
          placeholder="Filter by title, album, artist"
          value={search}
          onChange={(v) => {
            setSearch(v);
            setOffset(0);
          }}
        />
        <div className="flex flex-wrap gap-1">
          {ALL_STATES.map((s) => (
            <Button
              size="sm"
              key={s}
              onPress={() => toggleState(s)}
              aria-pressed={states.has(s)}
              variant={states.has(s) ? "primary" : "secondary"}
            >
              {STATE_STYLES[s].label}
              {q.data?.counts[s] ? ` ${q.data.counts[s]}` : ""}
            </Button>
          ))}
          {states.size > 0 && (
            <Button variant="ghost" size="sm" onPress={() => setStates(new Set())}>
              clear
            </Button>
          )}
        </div>
      </div>
      {selected.size > 0 && (
        <GlassCard strong className="flex flex-wrap items-center gap-2 p-2 pop-in">
          <span className="text-sm text-foreground px-2">{selected.size} selected</span>
          {(["retry", "watch", "unwatch", "cancel", "remove"] as const).map((a) => (
            <Button variant="secondary" size="sm" key={a} className="capitalize" onPress={() => bulk.mutate(a)} isDisabled={bulk.isPending}>
              {a}
            </Button>
          ))}
          <Button variant="ghost" size="sm"  onPress={() => setSelected(new Set())}>
            Deselect
          </Button>
        </GlassCard>
      )}
      <GlassCard>
        {q.isLoading ? (
          <PageLoader />
        ) : q.error || !q.data ? (
          <div className="p-4">
            <ErrorBox error={q.error} />
          </div>
        ) : q.data.items.length === 0 ? (
          <EmptyState title="No tracks match" />
        ) : (
          <ItemTable
            items={q.data.items}
            onOpen={onOpenItem}
            selected={selected}
            onToggle={toggleOne}
            onToggleAll={toggleAll}
          />
        )}
      </GlassCard>
      {q.data && <Pager total={q.data.total} limit={limit} offset={offset} onChange={setOffset} />}
    </div>
  );
}

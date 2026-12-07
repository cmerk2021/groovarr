import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Ban,
  CheckCircle2,
  Eye,
  EyeOff,
  FolderTree,
  RefreshCw,
  RotateCcw,
  Trash2,
  AlertTriangle,
  ThumbsDown,
} from "lucide-react";
import type { ReactNode } from "react";
import { api, type Candidate, type ItemAction, type ItemState, type ItemSummary } from "../api";
import { absoluteTime, basename, dirname, formatBytes, formatDuration, formatSeconds, formatSpeed, relativeTime } from "../lib/format";
import { useToast } from "./toast";
import { Badge, ConfirmButton, Cover, Drawer, ErrorBox, PageLoader, ProgressBar, Spinner, StateBadge } from "./ui";

const RETRYABLE: ItemState[] = ["failed", "unavailable", "cancelled", "watching"];
const CANCELLABLE: ItemState[] = [
  "pending",
  "searching",
  "matching",
  "awaiting_approval",
  "downloading",
  "processing",
  "failed",
  "unavailable",
  "watching",
];
const TERMINAL: ItemState[] = ["completed", "failed", "unavailable", "cancelled"];

/** Mirrors backend app/api/queue.py::_actions. */
export function actionsFor(state: ItemState): ItemAction[] {
  const a: ItemAction[] = [];
  if (RETRYABLE.includes(state)) a.push("retry");
  if (state === "unavailable" || state === "failed") a.push("watch");
  if (state === "watching") a.push("unwatch");
  if (state === "completed") a.push("redownload");
  if (state === "awaiting_approval") a.push("reject");
  if (CANCELLABLE.includes(state) && !TERMINAL.includes(state) && state !== "watching") a.push("cancel");
  if (TERMINAL.includes(state)) a.push("remove");
  return a;
}

const ACTION_META: Record<ItemAction, { label: string; icon: ReactNode; confirm?: string; done: string }> = {
  retry: { label: "Retry", icon: <RotateCcw className="h-3.5 w-3.5" />, done: "Queued for retry" },
  cancel: { label: "Cancel", icon: <Ban className="h-3.5 w-3.5" />, confirm: "Cancel?", done: "Cancelled" },
  watch: { label: "Watch", icon: <Eye className="h-3.5 w-3.5" />, done: "Watching — Groovarr will retry about hourly" },
  unwatch: { label: "Unwatch", icon: <EyeOff className="h-3.5 w-3.5" />, done: "Stopped watching" },
  redownload: {
    label: "Re-download",
    icon: <RefreshCw className="h-3.5 w-3.5" />,
    confirm: "Re-download?",
    done: "Re-download / upgrade queued",
  },
  reject: { label: "Reject", icon: <ThumbsDown className="h-3.5 w-3.5" />, confirm: "Reject all?", done: "Marked unavailable" },
  remove: { label: "Remove", icon: <Trash2 className="h-3.5 w-3.5" />, confirm: "Remove?", done: "Removed from queue" },
};

export function useItemAction() {
  const qc = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: ({ id, action }: { id: number; action: ItemAction }) => api.itemAction(id, action),
    onSuccess: (_d, v) => {
      toast.success(ACTION_META[v.action].done);
      for (const k of ["queue", "requests", "request", "item", "approvals", "wanted", "status", "library"])
        qc.invalidateQueries({ queryKey: [k] });
    },
    onError: (e) => toast.error(e),
  });
}

export function ItemActions({
  item,
  compact,
}: {
  item: { id: number; state: ItemState; actions?: string[] };
  compact?: boolean;
}) {
  const action = useItemAction();
  // Prefer the backend's list; fall back to local rules for older payloads.
  const acts = item.actions
    ? (item.actions.filter((a) => a in ACTION_META) as ItemAction[])
    : actionsFor(item.state);
  return (
    <div className="flex flex-wrap justify-end gap-1" onClick={(e) => e.stopPropagation()}>
      {acts.map((a) => {
        const meta = ACTION_META[a];
        const content = (
          <>
            {meta.icon}
            {!compact && meta.label}
          </>
        );
        return meta.confirm ? (
          <ConfirmButton
            key={a}
            title={meta.label}
            confirmLabel={meta.confirm}
            disabled={action.isPending}
            onConfirm={() => action.mutate({ id: item.id, action: a })}
          >
            {content}
          </ConfirmButton>
        ) : (
          <button
            key={a}
            type="button"
            title={meta.label}
            className="btn-secondary btn-sm"
            disabled={action.isPending}
            onClick={() => action.mutate({ id: item.id, action: a })}
          >
            {content}
          </button>
        );
      })}
    </div>
  );
}

export function ItemInfoLine({ item }: { item: ItemSummary }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs">
      {item.source_format && <Badge>{item.source_format}</Badge>}
      {item.lossy_source && (
        <Badge tone="amber" title="The best available source was lossy">
          lossy source
        </Badge>
      )}
      {item.state === "failed" && item.error && (
        <span className="text-red-300 truncate max-w-md" title={item.error}>
          {item.failed_stage ? `[${item.failed_stage}] ` : ""}
          {item.error}
        </span>
      )}
      {item.state === "watching" && item.next_retry_at && (
        <span className="text-teal-300">next try {relativeTime(item.next_retry_at)}</span>
      )}
      {item.note && item.state !== "failed" && (
        <span className="text-slate-400 truncate max-w-md" title={item.note}>
          {item.note}
        </span>
      )}
    </div>
  );
}

export function StateCell({ item }: { item: ItemSummary }) {
  return (
    <div className="min-w-[8rem]">
      <StateBadge state={item.state} />
      {item.state === "downloading" && (
        <div className="mt-1 flex items-center gap-2">
          <ProgressBar value={item.progress} />
          <span className="text-[10px] tabular-nums text-slate-400">{Math.round(item.progress)}%</span>
        </div>
      )}
      {item.attempts > 1 && item.state !== "completed" && (
        <div className="text-[10px] text-slate-500 mt-0.5">attempt {item.attempts}</div>
      )}
    </div>
  );
}

export function ItemTable({
  items,
  onOpen,
  selected,
  onToggle,
  onToggleAll,
  showAlbum = true,
}: {
  items: ItemSummary[];
  onOpen: (id: number) => void;
  selected?: Set<number>;
  onToggle?: (id: number) => void;
  onToggleAll?: (ids: number[]) => void;
  showAlbum?: boolean;
}) {
  const allSelected = !!selected && items.length > 0 && items.every((i) => selected.has(i.id));
  return (
    <div className="overflow-x-auto">
      <table className="table-base">
        <thead>
          <tr>
            {selected && (
              <th className="w-8">
                <input
                  type="checkbox"
                  className="accent-[#35c5a4]"
                  checked={allSelected}
                  onChange={() => onToggleAll?.(allSelected ? [] : items.map((i) => i.id))}
                  aria-label="Select all"
                />
              </th>
            )}
            <th>Track</th>
            {showAlbum && <th className="hidden md:table-cell">Album</th>}
            <th>State</th>
            <th className="hidden lg:table-cell">Info</th>
            <th className="text-right">Actions</th>
          </tr>
        </thead>
        <tbody>
          {items.map((it) => (
            <tr key={it.id} className="hover:bg-base-850 cursor-pointer" onClick={() => onOpen(it.id)}>
              {selected && (
                <td onClick={(e) => e.stopPropagation()}>
                  <input
                    type="checkbox"
                    className="accent-[#35c5a4]"
                    checked={selected.has(it.id)}
                    onChange={() => onToggle?.(it.id)}
                    aria-label={`Select ${it.title}`}
                  />
                </td>
              )}
              <td>
                <div className="text-slate-100">{it.title}</div>
                <div className="text-xs text-slate-400">{it.artists.join(", ")}</div>
              </td>
              {showAlbum && (
                <td className="hidden md:table-cell text-xs text-slate-400">
                  {it.album}
                  <div className="text-slate-600">
                    {it.album_artist} · #{it.track_number}
                  </div>
                </td>
              )}
              <td>
                <StateCell item={it} />
              </td>
              <td className="hidden lg:table-cell max-w-sm">
                <ItemInfoLine item={it} />
              </td>
              <td>
                <ItemActions item={it} compact />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const BREAKDOWN_LABELS: Record<string, string> = {
  title: "title",
  artist: "artist",
  album: "album",
  track_number: "track #",
  duration: "duration",
  quality: "quality",
  peer: "peer",
  keywords: "keywords",
  fake_lossless: "fake lossless",
};

export function BreakdownChips({ breakdown }: { breakdown: Candidate["breakdown"] }) {
  const notes = Array.isArray(breakdown._notes) ? (breakdown._notes as string[]) : [];
  return (
    <div className="flex flex-wrap gap-1">
      {Object.entries(breakdown)
        .filter(([k]) => k !== "_notes")
        .map(([k, v]) => {
          const n = typeof v === "number" ? v : 0;
          return (
            <span
              key={k}
              className={`chip ${n < 0 ? "bg-red-600/25 text-red-300" : n === 0 ? "bg-base-700 text-slate-500" : "bg-base-700 text-slate-300"}`}
            >
              {BREAKDOWN_LABELS[k] ?? k} {n > 0 ? "+" : ""}
              {Number.isInteger(n) ? n : n.toFixed(1)}
            </span>
          );
        })}
      {notes.map((n) => (
        <span key={n} className="chip bg-amber-500/15 text-amber-300">
          {n}
        </span>
      ))}
    </div>
  );
}

export function ScorePill({ score }: { score: number }) {
  const cls =
    score >= 80 ? "bg-emerald-600/30 text-emerald-300" : score >= 40 ? "bg-amber-500/25 text-amber-300" : "bg-red-600/25 text-red-300";
  return <span className={`chip text-sm font-bold tabular-nums ${cls}`}>{Math.round(score)}</span>;
}

export function formatQuality(c: Candidate): string {
  const parts = [c.extension.toUpperCase()];
  if (c.bitrate) parts.push(`${c.bitrate} kbps`);
  if (c.bit_depth) parts.push(`${c.bit_depth}-bit`);
  if (c.sample_rate) parts.push(`${(c.sample_rate / 1000).toFixed(1)} kHz`);
  return parts.join(" · ");
}

export function CandidateTable({
  candidates,
  selectedId,
  onApprove,
  approving,
}: {
  candidates: Candidate[];
  selectedId?: number | null;
  onApprove?: (c: Candidate) => void;
  approving?: boolean;
}) {
  if (!candidates.length) return <div className="text-sm text-slate-500">No candidates.</div>;
  return (
    <div className="space-y-2">
      {candidates.map((c) => (
        <div
          key={c.id}
          className={`rounded-md border p-3 ${
            c.id === selectedId ? "border-accent/70 bg-accent-muted/20" : "border-base-700 bg-base-850"
          } ${c.tried && c.id !== selectedId ? "opacity-60" : ""}`}
        >
          <div className="flex flex-wrap items-start gap-3">
            <ScorePill score={c.score} />
            <div className="min-w-0 flex-1">
              <div className="text-sm text-slate-100 break-all">{basename(c.filename)}</div>
              <div className="text-xs text-slate-500 break-all">
                <span className="text-slate-400">{c.username}</span> · {dirname(c.filename)}
              </div>
              <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-400 mt-1">
                <span>{formatQuality(c)}</span>
                <span>{formatSeconds(c.length)}</span>
                <span>{formatBytes(c.size)}</span>
                <span>
                  {formatSpeed(c.upload_speed)} · {c.free_slot ? "free slot" : "no free slot"} · queue {c.queue_length}
                </span>
                {c.via_album_folder && (
                  <span className="flex items-center gap-1 text-teal-300">
                    <FolderTree className="h-3 w-3" /> album folder
                  </span>
                )}
                {c.id === selectedId && <span className="text-accent">selected</span>}
                {c.tried && <span className="text-slate-500">tried</span>}
              </div>
              <div className="mt-2">
                <BreakdownChips breakdown={c.breakdown} />
              </div>
            </div>
            {onApprove && (
              <button className="btn-primary btn-sm" disabled={approving || c.tried} onClick={() => onApprove(c)}>
                <CheckCircle2 className="h-3.5 w-3.5" /> Approve
              </button>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

export function ItemDrawer({ itemId, onClose }: { itemId: number | null; onClose: () => void }) {
  const q = useQuery({
    queryKey: ["item", itemId],
    queryFn: () => api.item(itemId!),
    enabled: itemId !== null,
  });
  const qc = useQueryClient();
  const toast = useToast();
  const approve = useMutation({
    mutationFn: (c: Candidate) => api.approve(itemId!, c.id),
    onSuccess: () => {
      toast.success("Approved — download will start shortly");
      for (const k of ["item", "queue", "approvals", "request", "status"]) qc.invalidateQueries({ queryKey: [k] });
    },
    onError: (e) => toast.error(e),
  });
  const it = q.data;
  return (
    <Drawer open={itemId !== null} onClose={onClose} title={it ? `${it.title} — ${it.artists.join(", ")}` : "Item"}>
      {q.isLoading ? (
        <PageLoader />
      ) : q.error || !it ? (
        <ErrorBox error={q.error ?? "Item not found"} />
      ) : (
        <div className="space-y-6">
          <div className="flex gap-4">
            <Cover url={it.image_url} size="h-24 w-24" />
            <div className="min-w-0 flex-1 space-y-2">
              <div className="flex items-center gap-2 flex-wrap">
                <StateCell item={it} />
                {it.lossy_source && <Badge tone="amber">lossy source</Badge>}
                {it.source_format && <Badge>{it.source_format}</Badge>}
              </div>
              <ItemActions item={it} />
            </div>
          </div>

          {it.state === "failed" && (
            <div className="rounded-md border border-red-800 bg-red-950/30 p-3 text-sm">
              <div className="flex items-center gap-2 font-medium text-red-300">
                <AlertTriangle className="h-4 w-4" /> Failed{it.failed_stage ? ` at ${it.failed_stage}` : ""}
              </div>
              <div className="text-red-200/90 mt-1 whitespace-pre-line">{it.error}</div>
            </div>
          )}
          {it.note && <div className="rounded-md border border-base-600 bg-base-850 p-3 text-sm text-slate-300">{it.note}</div>}

          <dl className="grid grid-cols-2 md:grid-cols-3 gap-x-4 gap-y-2 text-sm">
            <Info label="Album">{it.album}</Info>
            <Info label="Album artist">{it.album_artist}</Info>
            <Info label="Track">
              {it.track_number}/{it.total_tracks}
              {it.total_discs > 1 && ` · disc ${it.disc_number}/${it.total_discs}`}
            </Info>
            <Info label="Duration">{formatDuration(it.duration_ms)}</Info>
            <Info label="Released">{it.release_date ?? "–"}</Info>
            <Info label="ISRC">{it.isrc ?? "–"}</Info>
            <Info label="Attempts">{it.attempts}</Info>
            <Info label="Request">{it.request ? `${it.request.kind}: ${it.request.title}` : "–"}</Info>
            <Info label="Lyrics">{it.lyrics_status ?? "–"}</Info>
            {it.library_path && (
              <div className="col-span-2 md:col-span-3">
                <Info label="Library path">
                  <span className="font-mono text-xs break-all">/music/{it.library_path}</span>
                </Info>
              </div>
            )}
          </dl>

          <section>
            <h3 className="label">Timeline</h3>
            <ol className="relative border-l border-base-600 ml-2 space-y-3">
              {it.history.map((h) => (
                <li key={h.id} className="ml-4">
                  <span className="absolute -left-1.5 mt-1.5 h-3 w-3 rounded-full border-2 border-base-900 bg-base-600" />
                  <div className="flex flex-wrap items-center gap-2">
                    <StateBadge state={h.state} animate={false} />
                    <span className="text-xs text-slate-500" title={absoluteTime(h.ts)}>
                      {absoluteTime(h.ts)}
                    </span>
                  </div>
                  {h.detail && <div className="text-sm text-slate-300 mt-0.5 break-words">{h.detail}</div>}
                </li>
              ))}
            </ol>
          </section>

          <section>
            <h3 className="label">Candidates ({it.candidates.length})</h3>
            <CandidateTable
              candidates={it.candidates}
              selectedId={it.selected_candidate_id}
              onApprove={it.state === "awaiting_approval" ? (c) => approve.mutate(c) : undefined}
              approving={approve.isPending}
            />
          </section>

          {it.downloads.length > 0 && (
            <section>
              <h3 className="label">Downloads</h3>
              <div className="overflow-x-auto">
                <table className="table-base">
                  <thead>
                    <tr>
                      <th>File</th>
                      <th>User</th>
                      <th>State</th>
                      <th>Started</th>
                    </tr>
                  </thead>
                  <tbody>
                    {it.downloads.map((d) => (
                      <tr key={d.id}>
                        <td className="text-xs break-all">{basename(d.filename)}</td>
                        <td className="text-xs">{d.username}</td>
                        <td className="text-xs">
                          {d.state}
                          {d.slskd_state && <div className="text-slate-500">{d.slskd_state}</div>}
                        </td>
                        <td className="text-xs text-slate-400">{relativeTime(d.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
          {q.isFetching && <Spinner />}
        </div>
      )}
    </Drawer>
  );
}

function Info({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="text-slate-200 truncate">{children}</dd>
    </div>
  );
}

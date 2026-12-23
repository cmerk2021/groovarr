import { Button, Chip, Table } from "@heroui/react";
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
import { memo, useState, type ReactNode } from "react";
import { api, type Candidate, type ItemAction, type ItemState, type ItemSummary } from "../api";
import { absoluteTime, basename, dirname, formatBytes, formatDuration, formatSeconds, formatSpeed, relativeTime } from "../lib/format";
import { useToast } from "./toast";
import { Badge, CheckboxField, ConfirmButton, Cover, Drawer, ErrorBox, PageLoader, ProgressBar, Spinner, StateBadge } from "./ui";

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
          <Button variant="secondary" size="sm"
            key={a}
            aria-label={meta.label}
            
            isDisabled={action.isPending}
            onPress={() => action.mutate({ id: item.id, action: a })}
          >
            {content}
          </Button>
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
        <span className="text-danger truncate max-w-md" title={item.error}>
          {item.failed_stage ? `[${item.failed_stage}] ` : ""}
          {item.error}
        </span>
      )}
      {item.state === "watching" && item.next_retry_at && (
        <span className="text-success">next try {relativeTime(item.next_retry_at)}</span>
      )}
      {item.note && item.state !== "failed" && (
        <span className="text-muted truncate max-w-md" title={item.note}>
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
          <span className="text-[10px] tabular-nums text-muted">{Math.round(item.progress)}%</span>
        </div>
      )}
      {item.attempts > 1 && item.state !== "completed" && (
        <div className="text-[10px] text-muted mt-0.5">attempt {item.attempts}</div>
      )}
    </div>
  );
}

const ROW_PAGE = 100;

/**
 * Queue item table. A plain <table> (styled with HeroUI's table classes) with memoised rows: the
 * React Aria table rebuilt its whole collection on every live update, which made long playlists lag.
 * Rows render in pages of ROW_PAGE so a 1000-track request does not mount 1000 rows at once.
 */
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
  const [shown, setShown] = useState(ROW_PAGE);
  const allSelected = !!selected && items.length > 0 && items.every((i) => selected.has(i.id));
  const selectable = !!selected;
  const visible = items.length > shown ? items.slice(0, shown) : items;
  const albumCls = showAlbum ? "hidden md:table-cell" : "hidden";
  return (
    <div className="table-root table-root--secondary">
      <div className="table__scroll-container">
        <table className="table__content w-full" aria-label="Queue items">
          <thead className="table__header">
            <tr>
              {selectable && (
                <th className="table__column w-8">
                  <CheckboxField
                    checked={allSelected}
                    onChange={() => onToggleAll?.(allSelected ? [] : items.map((i) => i.id))}
                    title="Select all"
                  />
                </th>
              )}
              <th className="table__column text-left">Track</th>
              <th className={`table__column text-left ${albumCls}`}>Album</th>
              <th className="table__column text-left">State</th>
              <th className="table__column text-left hidden lg:table-cell">Info</th>
              <th className="table__column text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="table__body">
            {visible.map((it) => (
              <ItemRow
                key={it.id}
                item={it}
                onOpen={onOpen}
                selectable={selectable}
                isSelected={!!selected?.has(it.id)}
                onToggle={onToggle}
                albumCls={albumCls}
              />
            ))}
          </tbody>
        </table>
      </div>
      {items.length > shown && (
        <div className="flex justify-center p-2">
          <Button variant="ghost" size="sm" onPress={() => setShown(shown + ROW_PAGE * 2)}>
            Show more ({items.length - shown} hidden)
          </Button>
        </div>
      )}
    </div>
  );
}

const ItemRow = memo(function ItemRow({
  item: it,
  onOpen,
  selectable,
  isSelected,
  onToggle,
  albumCls,
}: {
  item: ItemSummary;
  onOpen: (id: number) => void;
  selectable: boolean;
  isSelected: boolean;
  onToggle?: (id: number) => void;
  albumCls: string;
}) {
  return (
    <tr
      className="table__row cursor-pointer"
      tabIndex={0}
      onClick={() => onOpen(it.id)}
      onKeyDown={(e) => {
        if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault();
          onOpen(it.id);
        }
      }}
    >
      {selectable && (
        <td className="table__cell" onClick={(e) => e.stopPropagation()}>
          <CheckboxField checked={isSelected} onChange={() => onToggle?.(it.id)} title={`Select ${it.title}`} />
        </td>
      )}
      <td className="table__cell">
        <div className="font-medium">{it.title}</div>
        <div className="text-xs text-muted">{it.artists.join(", ")}</div>
      </td>
      <td className={`table__cell ${albumCls}`}>
        <span className="text-xs text-muted">
          {it.album}
          <div className="opacity-70">
            {it.album_artist} · #{it.track_number}
          </div>
        </span>
      </td>
      <td className="table__cell">
        <StateCell item={it} />
      </td>
      <td className="table__cell hidden lg:table-cell max-w-sm">
        <ItemInfoLine item={it} />
      </td>
      <td className="table__cell">
        <ItemActions item={it} compact />
      </td>
    </tr>
  );
});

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
            <Chip key={k} size="sm" variant="soft" color={n < 0 ? "danger" : "default"}>
              <Chip.Label>
                {BREAKDOWN_LABELS[k] ?? k} {n > 0 ? "+" : ""}
                {Number.isInteger(n) ? n : n.toFixed(1)}
              </Chip.Label>
            </Chip>
          );
        })}
      {notes.map((n) => (
        <Chip key={n} size="sm" variant="soft" color="warning">
          <Chip.Label>{n}</Chip.Label>
        </Chip>
      ))}
    </div>
  );
}

export function ScorePill({ score }: { score: number }) {
  return (
    <Chip size="md" variant="soft" color={score >= 80 ? "success" : score >= 40 ? "warning" : "danger"}>
      <Chip.Label>
        <span className="font-bold tabular-nums">{Math.round(score)}</span>
      </Chip.Label>
    </Chip>
  );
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
  if (!candidates.length) return <div className="text-sm text-muted">No candidates.</div>;
  return (
    <div className="space-y-2">
      {candidates.map((c) => (
        <div
          key={c.id}
          className={`rounded-xl border p-3 smooth-state ${
            c.id === selectedId ? "border-accent/70 bg-accent/10" : "border-separator bg-default/40"
          } ${c.tried && c.id !== selectedId ? "opacity-60" : ""}`}
        >
          <div className="flex flex-wrap items-start gap-3">
            <ScorePill score={c.score} />
            <div className="min-w-0 flex-1">
              <div className="text-sm text-foreground break-all">{basename(c.filename)}</div>
              <div className="text-xs text-muted break-all">
                <span className="text-muted">{c.username}</span> · {dirname(c.filename)}
              </div>
              <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted mt-1">
                <span>{formatQuality(c)}</span>
                <span>{formatSeconds(c.length)}</span>
                <span>{formatBytes(c.size)}</span>
                <span>
                  {formatSpeed(c.upload_speed)} · {c.free_slot ? "free slot" : "no free slot"} · queue {c.queue_length}
                </span>
                {c.via_album_folder && (
                  <span className="flex items-center gap-1 text-success">
                    <FolderTree className="h-3 w-3" /> album folder
                  </span>
                )}
                {c.id === selectedId && <span className="text-accent">selected</span>}
                {c.tried && <span className="text-muted">tried</span>}
              </div>
              <div className="mt-2">
                <BreakdownChips breakdown={c.breakdown} />
              </div>
            </div>
            {onApprove && (
              <Button size="sm"  isDisabled={approving || c.tried} onPress={() => onApprove(c)}>
                <CheckCircle2 className="h-3.5 w-3.5" /> Approve
              </Button>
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
            <div className="rounded-xl border border-danger/50 bg-danger/10 p-3 text-sm">
              <div className="flex items-center gap-2 font-medium text-danger">
                <AlertTriangle className="h-4 w-4" /> Failed{it.failed_stage ? ` at ${it.failed_stage}` : ""}
              </div>
              <div className="text-danger/90 mt-1 whitespace-pre-line">{it.error}</div>
            </div>
          )}
          {it.note && <div className="rounded-md border border-separator bg-default p-3 text-sm text-foreground">{it.note}</div>}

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
            <h3 className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">Timeline</h3>
            <ol className="relative border-l border-separator ml-2 space-y-3">
              {it.history.map((h) => (
                <li key={h.id} className="ml-4">
                  <span className="absolute -left-1.5 mt-1.5 h-3 w-3 rounded-full border-2 border-separator bg-default" />
                  <div className="flex flex-wrap items-center gap-2">
                    <StateBadge state={h.state} animate={false} />
                    <span className="text-xs text-muted" title={absoluteTime(h.ts)}>
                      {absoluteTime(h.ts)}
                    </span>
                  </div>
                  {h.detail && <div className="text-sm text-foreground mt-0.5 break-words">{h.detail}</div>}
                </li>
              ))}
            </ol>
          </section>

          <section>
            <h3 className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">Candidates ({it.candidates.length})</h3>
            <CandidateTable
              candidates={it.candidates}
              selectedId={it.selected_candidate_id}
              onApprove={it.state === "awaiting_approval" ? (c) => approve.mutate(c) : undefined}
              approving={approve.isPending}
            />
          </section>

          {it.downloads.length > 0 && (
            <section>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">Downloads</h3>
              <Table>
                <Table.ScrollContainer>
                  <Table.Content aria-label="Downloads">
                    <Table.Header>
                      <Table.Column id="f" isRowHeader>File</Table.Column>
                      <Table.Column id="u">User</Table.Column>
                      <Table.Column id="s">State</Table.Column>
                      <Table.Column id="t">Started</Table.Column>
                    </Table.Header>
                    <Table.Body>
                      {it.downloads.map((d) => (
                        <Table.Row key={d.id} id={d.id}>
                          <Table.Cell><span className="text-xs break-all">{basename(d.filename)}</span></Table.Cell>
                          <Table.Cell><span className="text-xs">{d.username}</span></Table.Cell>
                          <Table.Cell>
                            <span className="text-xs">
                              {d.state}
                              {d.slskd_state && <div className="text-muted">{d.slskd_state}</div>}
                            </span>
                          </Table.Cell>
                          <Table.Cell><span className="text-xs text-muted">{relativeTime(d.created_at)}</span></Table.Cell>
                        </Table.Row>
                      ))}
                    </Table.Body>
                  </Table.Content>
                </Table.ScrollContainer>
              </Table>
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
      <dt className="text-[11px] uppercase tracking-wide text-muted">{label}</dt>
      <dd className="text-foreground truncate">{children}</dd>
    </div>
  );
}

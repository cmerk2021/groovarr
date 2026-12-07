import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, CheckSquare, Eye, EyeOff, RotateCcw, Search, Trash2, UserX } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, type ApprovalItem, type Candidate, type ItemSummary } from "../api";
import { CandidateTable, ItemDrawer, ItemInfoLine, useItemAction } from "../components/items";
import { useToast } from "../components/toast";
import { ConfirmButton, Cover, EmptyState, ErrorBox, PageHeader, PageLoader, StateBadge } from "../components/ui";
import { absoluteTime, formatDuration, relativeTime } from "../lib/format";

function invalidateAll(qc: ReturnType<typeof useQueryClient>) {
  for (const k of ["approvals", "queue", "requests", "request", "item", "status", "wanted"]) qc.invalidateQueries({ queryKey: [k] });
}

export function ApprovalsPage() {
  const q = useQuery({ queryKey: ["approvals"], queryFn: api.approvals });
  if (q.isLoading) return <PageLoader />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  return (
    <div>
      <PageHeader
        title="Approvals"
        subtitle="Matches that scored between the floor and the auto-download threshold. Pick the right file, or reject."
      />
      {q.data.items.length === 0 ? (
        <EmptyState title="Nothing to review" icon={<CheckSquare className="h-10 w-10" />}>
          Low-confidence matches will show up here.
        </EmptyState>
      ) : (
        <div className="space-y-4">
          {q.data.items.map((it) => (
            <ApprovalCard key={it.id} item={it} />
          ))}
        </div>
      )}
    </div>
  );
}

function ApprovalCard({ item }: { item: ApprovalItem }) {
  const qc = useQueryClient();
  const toast = useToast();
  const approve = useMutation({
    mutationFn: (c: Candidate) => api.approve(item.id, c.id),
    onSuccess: () => {
      toast.success(`Approved "${item.title}"`);
      invalidateAll(qc);
    },
    onError: (e) => toast.error(e),
  });
  const reject = useMutation({
    mutationFn: () => api.itemAction(item.id, "reject"),
    onSuccess: () => {
      toast.success(`"${item.title}" marked unavailable`);
      invalidateAll(qc);
    },
    onError: (e) => toast.error(e),
  });
  const research = useMutation({
    mutationFn: () => api.research(item.id),
    onSuccess: () => {
      toast.success("Searching again");
      invalidateAll(qc);
    },
    onError: (e) => toast.error(e),
  });
  return (
    <div className="card p-4">
      <div className="flex flex-wrap items-start gap-4 mb-3">
        <Cover url={item.image_url} size="h-14 w-14" />
        <div className="min-w-0 flex-1">
          <div className="text-lg text-slate-100">{item.title}</div>
          <div className="text-sm text-slate-400">
            {item.artists.join(", ")} · {item.album} · #{item.track_number} · {formatDuration(item.duration_ms)}
          </div>
          <div className="mt-1">
            <ItemInfoLine item={item} />
          </div>
        </div>
        <div className="flex gap-2">
          <button className="btn-secondary btn-sm" onClick={() => research.mutate()} disabled={research.isPending}>
            <Search className="h-3.5 w-3.5" /> Search again
          </button>
          <ConfirmButton confirmLabel="Reject all?" onConfirm={() => reject.mutate()} disabled={reject.isPending}>
            <Ban className="h-3.5 w-3.5" /> Reject
          </ConfirmButton>
        </div>
      </div>
      <CandidateTable candidates={item.candidates} onApprove={(c) => approve.mutate(c)} approving={approve.isPending} />
    </div>
  );
}

export function WantedPage() {
  const q = useQuery({ queryKey: ["wanted"], queryFn: api.wanted });
  const [openItem, setOpenItem] = useState<number | null>(null);
  const action = useItemAction();
  const qc = useQueryClient();
  const toast = useToast();
  const unmonitor = useMutation({
    mutationFn: (id: number) => api.unmonitor(id),
    onSuccess: () => {
      toast.success("No longer monitoring");
      qc.invalidateQueries({ queryKey: ["wanted"] });
      qc.invalidateQueries({ queryKey: ["spotify"] });
    },
    onError: (e) => toast.error(e),
  });
  if (q.isLoading) return <PageLoader />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  const watching = q.data.items.filter((i) => i.state === "watching");
  const unavailable = q.data.items.filter((i) => i.state === "unavailable");
  const watchAll = async () => {
    for (const i of unavailable) await action.mutateAsync({ id: i.id, action: "watch" }).catch(() => undefined);
  };
  return (
    <div className="space-y-8">
      <PageHeader
        title="Wanted"
        subtitle="Tracks nobody is sharing right now. Watched tracks are retried about hourly when the search budget has room."
        actions={
          unavailable.length > 0 && (
            <button className="btn-secondary" onClick={watchAll} disabled={action.isPending}>
              <Eye className="h-4 w-4" /> Watch all unavailable
            </button>
          )
        }
      />
      <section>
        <h2 className="label">Watching ({watching.length})</h2>
        <WantedList
          items={watching}
          empty="No watched tracks."
          onOpen={setOpenItem}
          render={(i) => (
            <>
              <span className="text-xs text-teal-300" title={absoluteTime(i.next_retry_at)}>
                next try {relativeTime(i.next_retry_at)}
              </span>
              <button className="btn-secondary btn-sm" onClick={() => action.mutate({ id: i.id, action: "retry" })}>
                <RotateCcw className="h-3.5 w-3.5" /> Retry now
              </button>
              <button className="btn-secondary btn-sm" onClick={() => action.mutate({ id: i.id, action: "unwatch" })}>
                <EyeOff className="h-3.5 w-3.5" /> Unwatch
              </button>
            </>
          )}
        />
      </section>
      <section>
        <h2 className="label">Unavailable ({unavailable.length})</h2>
        <WantedList
          items={unavailable}
          empty="Nothing unavailable."
          onOpen={setOpenItem}
          render={(i) => (
            <>
              <button className="btn-secondary btn-sm" onClick={() => action.mutate({ id: i.id, action: "watch" })}>
                <Eye className="h-3.5 w-3.5" /> Watch
              </button>
              <button className="btn-secondary btn-sm" onClick={() => action.mutate({ id: i.id, action: "retry" })}>
                <RotateCcw className="h-3.5 w-3.5" /> Retry
              </button>
              <ConfirmButton confirmLabel="Remove?" onConfirm={() => action.mutate({ id: i.id, action: "remove" })}>
                <Trash2 className="h-3.5 w-3.5" />
              </ConfirmButton>
            </>
          )}
        />
      </section>
      <section>
        <h2 className="label">Monitored artists ({q.data.monitored_artists.length})</h2>
        {q.data.monitored_artists.length === 0 ? (
          <div className="text-sm text-slate-500">
            No monitored artists. Open an artist and enable "Monitor this artist" to queue new releases automatically.
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {q.data.monitored_artists.map((m) => (
              <div key={m.id} className="card p-3 flex items-center gap-3">
                <Cover url={m.image_url} size="h-12 w-12" rounded="rounded-full" />
                <div className="min-w-0 flex-1">
                  <Link to={`/artist/${m.spotify_artist_id}`} className="text-slate-100 hover:text-accent truncate block">
                    {m.name}
                  </Link>
                  <div className="text-xs text-slate-500">
                    since {new Date(m.monitored_since).toLocaleDateString()} · checked {relativeTime(m.last_checked)}
                  </div>
                </div>
                <ConfirmButton confirmLabel="Stop?" onConfirm={() => unmonitor.mutate(m.id)} title="Stop monitoring">
                  <UserX className="h-3.5 w-3.5" />
                </ConfirmButton>
              </div>
            ))}
          </div>
        )}
      </section>
      <ItemDrawer itemId={openItem} onClose={() => setOpenItem(null)} />
    </div>
  );
}

function WantedList({
  items,
  empty,
  onOpen,
  render,
}: {
  items: ItemSummary[];
  empty: string;
  onOpen: (id: number) => void;
  render: (i: ItemSummary) => ReactNode;
}) {
  if (!items.length) return <div className="text-sm text-slate-500">{empty}</div>;
  return (
    <div className="card divide-y divide-base-800">
      {items.map((i) => (
        <div key={i.id} className="flex flex-wrap items-center gap-3 p-3 hover:bg-base-850 cursor-pointer" onClick={() => onOpen(i.id)}>
          <Cover url={i.image_url} size="h-10 w-10" />
          <div className="min-w-0 flex-1">
            <div className="text-slate-100 truncate">{i.title}</div>
            <div className="text-xs text-slate-400 truncate">
              {i.artists.join(", ")} · {i.album}
            </div>
          </div>
          <StateBadge state={i.state} />
          <div className="flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
            {render(i)}
          </div>
        </div>
      ))}
    </div>
  );
}

import { Button, Chip, SearchField, Skeleton } from "@heroui/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowRight, Eye, RotateCcw, Trash2 } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, type DashboardData, type ItemState } from "../api";
import { GlassCard, useBackdrop } from "../components/glass";
import { RecommendationCard } from "../components/Recommendation";
import { StatusDot, HEALTH_DOT } from "../components/status";
import { useToast } from "../components/toast";
import { Badge, ConfirmButton, Cover, ErrorBox, PageHeader, PageLoader, ProgressBar, SectionTitle, STATE_STYLES, StateBadge } from "../components/ui";
import { formatBytes, formatSpeed, relativeTime } from "../lib/format";

function SearchBox({ large = false }: { large?: boolean }) {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (q.trim()) navigate(`/add?q=${encodeURIComponent(q.trim())}`);
  };
  return (
    <form onSubmit={submit} className={large ? "w-full max-w-xl" : "w-full sm:w-80"}>
      <SearchField aria-label="Search Spotify" value={q} onChange={setQ} fullWidth>
        <SearchField.Group>
          <SearchField.SearchIcon />
          <SearchField.Input placeholder="Search, or paste a Spotify link" />
          <SearchField.ClearButton />
        </SearchField.Group>
      </SearchField>
    </form>
  );
}

/** A tile whose numbers come from an external service: muted + warning dot when stale/unreachable. */
function Tile({
  title,
  children,
  muted,
  updatedAt,
  warn,
  className = "",
}: {
  title: string;
  children: ReactNode;
  muted?: boolean;
  updatedAt?: string | null;
  warn?: string;
  className?: string;
}) {
  return (
    <GlassCard className={`p-4 flex flex-col gap-2 smooth-state ${muted ? "is-muted" : ""} ${className}`}>
      <div className="flex items-center gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-muted">{title}</span>
        {warn && (
          <a href="#health-indicator" title={warn} aria-label={`${warn}. Go to the health indicator`} className="inline-flex items-center">
            <span className="inline-block h-2 w-2 rounded-full bg-warning pulse-dot" />
          </a>
        )}
        <div className="flex-1" />
        {updatedAt !== undefined && (
          <Chip size="sm" variant="soft">
            <Chip.Label>{updatedAt ? `updated ${relativeTime(updatedAt)}` : "no data yet"}</Chip.Label>
          </Chip>
        )}
      </div>
      {children}
    </GlassCard>
  );
}

const Big = ({ children }: { children: ReactNode }) => <div className="text-2xl font-semibold tabular-nums">{children}</div>;
const Sub = ({ children }: { children: ReactNode }) => <div className="text-xs text-muted">{children}</div>;

function StatTiles({ d }: { d: DashboardData }) {
  const h = d.health.services;
  const navUp = h.navidrome.status === "up" && !d.navidrome.stale;
  const slskdUp = h.slskd.status === "up" && !d.slskd.stale;
  const counts = Object.entries(d.queue.counts).filter(([, n]) => n) as [ItemState, number][];
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      <Tile title="Library">
        <Big>{d.library.tracks.toLocaleString()} <span className="text-sm font-normal text-muted">tracks</span></Big>
        <Sub>
          {d.library.albums.toLocaleString()} albums · {d.library.artists.toLocaleString()} artists · {formatBytes(d.library.disk_bytes)}
        </Sub>
      </Tile>
      <Tile title="Queue">
        <Big>{d.queue.active} <span className="text-sm font-normal text-muted">active</span></Big>
        <div className="flex flex-wrap gap-1">
          {counts.length === 0 && <Sub>Nothing queued</Sub>}
          {counts.map(([s, n]) => (
            <Badge key={s} tone={STATE_STYLES[s]?.tone}>{STATE_STYLES[s]?.label ?? s}: {n}</Badge>
          ))}
        </div>
      </Tile>
      <Tile title="Downloads today">
        <Big>{d.downloads_today}</Big>
        <Sub>tracks added to your library since midnight</Sub>
      </Tile>
      <Tile title="Services">
        <div className="flex flex-col gap-1.5">
          {(["slskd", "navidrome", "spotify"] as const).map((n) => (
            <div key={n} className="flex items-center gap-2 text-sm">
              <StatusDot state={HEALTH_DOT[h[n].status]} />
              <span className="capitalize">{n}</span>
              <span className="text-xs text-muted truncate">{h[n].status === "up" ? "" : h[n].message || h[n].status}</span>
            </div>
          ))}
        </div>
      </Tile>
      <Tile
        title="Navidrome"
        muted={!navUp}
        updatedAt={d.navidrome.updated_at}
        warn={!navUp ? "Navidrome is unreachable; showing the last known values" : undefined}
      >
        <Big>{d.navidrome.total_songs?.toLocaleString() ?? "–"} <span className="text-sm font-normal text-muted">songs</span></Big>
        <Sub>{d.navidrome.scanning ? "Scanning now…" : `Last scan ${d.navidrome.last_scan ? relativeTime(d.navidrome.last_scan) : "unknown"}`}</Sub>
      </Tile>
      <Tile
        title="slskd"
        muted={!slskdUp}
        updatedAt={d.slskd.updated_at}
        warn={!slskdUp ? "slskd is unreachable; showing the last known values" : undefined}
      >
        <Big>{d.slskd.transfer_speed_bps != null ? formatSpeed(d.slskd.transfer_speed_bps) : "–"}</Big>
        <Sub>
          Shares: {d.slskd.share_status ?? "unknown"}
          {d.slskd.active_transfers != null && ` · ${d.slskd.active_transfers} transfer${d.slskd.active_transfers === 1 ? "" : "s"}`}
        </Sub>
      </Tile>
    </div>
  );
}

function LiveActivity({ d }: { d: DashboardData }) {
  return (
    <GlassCard className="p-4 flex flex-col gap-3">
      <div className="flex items-center gap-2">
        <SectionTitle>Live activity</SectionTitle>
        <div className="flex-1" />
        {d.queue.pending_approvals > 0 && (
          <Link to="/approvals">
            <Chip color="warning" variant="soft">
              <Chip.Label>{d.queue.pending_approvals} awaiting approval</Chip.Label>
            </Chip>
          </Link>
        )}
      </div>
      {d.live.length === 0 ? (
        <div className="text-sm text-muted py-2">Nothing downloading or processing right now.</div>
      ) : (
        <ul className="flex flex-col gap-2">
          {d.live.map((it) => (
            <li key={it.id} className="flex items-center gap-3 fade-in">
              <Cover url={it.image_url} size="h-10 w-10" />
              <div className="min-w-0 flex-1">
                <Link to={`/queue?item=${it.id}`} className="block truncate text-sm font-medium hover:text-accent">{it.title}</Link>
                <div className="truncate text-xs text-muted">{it.artists.join(", ")}</div>
                {it.state === "downloading" && <ProgressBar value={it.progress * 100} label={`${it.title} progress`} className="mt-1" />}
              </div>
              <StateBadge state={it.state} />
            </li>
          ))}
        </ul>
      )}
    </GlassCard>
  );
}

function Attention({ d }: { d: DashboardData }) {
  const qc = useQueryClient();
  const toast = useToast();
  const done = (msg: string) => () => {
    toast.success(msg);
    for (const k of ["dashboard", "queue", "requests", "status", "library", "wanted", "approvals"]) qc.invalidateQueries({ queryKey: [k] });
  };
  const err = (e: unknown) => toast.error(e);
  const retry = useMutation({ mutationFn: (id: number) => api.itemAction(id, "retry"), onSuccess: done("Queued for retry"), onError: err });
  const watch = useMutation({ mutationFn: (id: number) => api.itemAction(id, "watch"), onSuccess: done("Watching: retried about hourly"), onError: err });
  const requeue = useMutation({ mutationFn: (id: number) => api.requeue(id), onSuccess: done("Re-queued"), onError: err });
  const forget = useMutation({ mutationFn: (id: number) => api.forget(id), onSuccess: done("Forgotten (files untouched)"), onError: err });
  const label = { failed: "Failed", unavailable: "Unavailable", missing: "Missing", awaiting_approval: "Awaiting approval" } as const;
  const tone = { failed: "red", unavailable: "orange", missing: "red", awaiting_approval: "amber" } as const;
  return (
    <GlassCard className="p-4 flex flex-col gap-3">
      <div className="flex items-center gap-2">
        <AlertTriangle className="h-4 w-4 text-warning" />
        <SectionTitle>Needs attention</SectionTitle>
      </div>
      {d.attention.length === 0 ? (
        <div className="text-sm text-muted py-2">All clear. Nothing failed, missing or waiting for you.</div>
      ) : (
        <ul className="flex flex-col gap-2">
          {d.attention.map((a) => (
            <li key={`${a.kind}-${a.id}`} className="flex flex-wrap items-center gap-3 fade-in">
              <Cover url={a.image_url} size="h-10 w-10" />
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium">{a.title}</div>
                <div className="truncate text-xs text-muted" title={a.error ?? undefined}>{a.error ?? a.subtitle}</div>
              </div>
              <Badge tone={tone[a.kind]}>{label[a.kind]}</Badge>
              <div className="flex gap-1">
                {a.kind === "failed" && (
                  <Button size="sm" variant="secondary" isDisabled={retry.isPending} onPress={() => retry.mutate(a.id)}>
                    <RotateCcw className="h-3.5 w-3.5" /> Retry
                  </Button>
                )}
                {a.kind === "unavailable" && (
                  <>
                    <Button size="sm" variant="secondary" isDisabled={watch.isPending} onPress={() => watch.mutate(a.id)}>
                      <Eye className="h-3.5 w-3.5" /> Watch
                    </Button>
                    <Button size="sm" variant="secondary" isDisabled={retry.isPending} onPress={() => retry.mutate(a.id)}>
                      <RotateCcw className="h-3.5 w-3.5" /> Retry
                    </Button>
                  </>
                )}
                {a.kind === "missing" && (
                  <>
                    <Button size="sm" variant="secondary" isDisabled={requeue.isPending} onPress={() => requeue.mutate(a.id)}>
                      <RotateCcw className="h-3.5 w-3.5" /> Re-queue
                    </Button>
                    <ConfirmButton confirmLabel="Forget?" title="Forget (database only)" onConfirm={() => forget.mutate(a.id)}>
                      <Trash2 className="h-3.5 w-3.5" /> Forget
                    </ConfirmButton>
                  </>
                )}
                {a.kind === "awaiting_approval" && (
                  <Link to="/approvals">
                    <Button size="sm" variant="secondary">Open approval <ArrowRight className="h-3.5 w-3.5" /></Button>
                  </Link>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </GlassCard>
  );
}

function DiscoverRow({ d, emptyLibrary }: { d: DashboardData; emptyLibrary: boolean }) {
  const navigate = useNavigate();
  const disc = d.discover;
  if (!disc.show) return null;
  let body: ReactNode;
  if (emptyLibrary) {
    body = <div className="text-sm text-muted py-2">Add some music and we'll suggest more.</div>;
  } else if (!disc.enabled) {
    body = (
      <div className="flex flex-wrap items-center gap-3 text-sm text-muted py-2">
        Discover is off. It suggests artists and albums based on what you own, using ListenBrainz and MusicBrainz.
        <Button size="sm" variant="secondary" onPress={() => navigate("/settings?tab=discover")}>Turn on in Settings</Button>
      </div>
    );
  } else if (disc.items.length === 0 && disc.building) {
    const p = disc.progress;
    body = (
      <div className="space-y-3">
        <div className="text-sm text-muted">
          Building your recommendations…{p && p.total ? ` ${p.done} of ${p.total} checked` : ""}
        </div>
        {p && p.total > 0 && <ProgressBar value={(p.done / p.total) * 100} label="Recommendation progress" className="max-w-sm" />}
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6 gap-3">
          {Array.from({ length: 6 }, (_, i) => (
            <GlassCard key={i} className="p-3 space-y-2">
              <Skeleton className="aspect-square w-full rounded-xl" />
              <Skeleton className="h-3 w-3/4 rounded-lg" />
              <Skeleton className="h-3 w-1/2 rounded-lg" />
            </GlassCard>
          ))}
        </div>
      </div>
    );
  } else if (disc.items.length === 0) {
    body = <div className="text-sm text-muted py-2">No recommendations yet. Run a refresh from the Discover page.</div>;
  } else {
    body = (
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6 gap-3">
        {disc.items.map((r) => (
          <RecommendationCard key={r.id} rec={r} />
        ))}
      </div>
    );
  }
  return (
    <section className="space-y-3">
      <div className="flex items-center gap-2">
        <SectionTitle>Discover</SectionTitle>
        <div className="flex-1" />
        <Link to="/discover" className="text-xs text-accent hover:underline">See more</Link>
      </div>
      {body}
    </section>
  );
}

export function DashboardPage() {
  const q = useQuery({
    queryKey: ["dashboard"],
    queryFn: api.dashboard,
    refetchInterval: 30000,
    placeholderData: (prev) => prev,
  });
  const d = q.data;
  useBackdrop({ theme: d && d.attention.length > 0 ? "amber" : "green" });

  if (q.isLoading) return <PageLoader />;
  if (q.error || !d) return <ErrorBox error={q.error ?? "No data"} title="Could not load the dashboard" />;
  const emptyLibrary = d.library.tracks === 0 && d.queue.active === 0 && Object.values(d.queue.counts).every((n) => !n);

  return (
    <div className="space-y-6">
      <PageHeader title="Dashboard" subtitle="What's happening in your library right now" actions={<SearchBox />} />
      {emptyLibrary && (
        <GlassCard strong className="p-8 sm:p-12 flex flex-col items-center text-center gap-4 pop-in">
          <h2 className="text-2xl sm:text-3xl font-semibold">Add your first music</h2>
          <p className="text-muted max-w-md">Search Spotify by artist, album or track, or paste a link. Groovarr finds it on Soulseek and files it in your library.</p>
          <SearchBox large />
        </GlassCard>
      )}
      <StatTiles d={d} />
      <div className="grid gap-4 lg:grid-cols-2">
        <LiveActivity d={d} />
        <Attention d={d} />
      </div>
      <DiscoverRow d={d} emptyLibrary={emptyLibrary} />
    </div>
  );
}

import { Button } from "@heroui/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Eye, RefreshCw } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api, type AlbumSimple, type Release, type ReleaseCategory } from "../api";
import { GlassCard, useBackdrop } from "../components/glass";
import { PreviewButton, type PreviewKind } from "../components/Preview";
import { useToast } from "../components/toast";
import {
  DestinationPanel,
  NoTracks,
  QueueButton,
  TrackChecklist,
  TrackStatusBadge,
  artistLinks,
  buildDestination,
  defaultDestination,
  useQueueRequest,
  useTrackSelection,
  type DestinationValue,
} from "../components/tracks";
import { Badge, CheckboxField, Cover, ErrorBox, PageLoader, SelectField, Toggle } from "../components/ui";
import { formatDuration, plural, year } from "../lib/format";

function DetailHeader({
  image,
  kind,
  title,
  subtitle,
  meta,
  round,
  preview,
}: {
  image: string | null;
  kind: string;
  title: string;
  subtitle?: ReactNode;
  meta?: ReactNode;
  round?: boolean;
  preview?: { kind: PreviewKind; id: string };
}) {
  return (
    <div className="flex flex-col sm:flex-row gap-5 mb-6">
      <Cover url={image} size="h-40 w-40 sm:h-48 sm:w-48" rounded={round ? "rounded-full" : "rounded-lg"} />
      <div className="flex flex-col justify-end min-w-0">
        <div className="text-xs font-semibold uppercase tracking-wider text-accent">{kind}</div>
        <h1 className="text-3xl font-bold mt-1 break-words">{title}</h1>
        {subtitle && <div className="mt-1">{subtitle}</div>}
        {meta && <div className="text-sm text-muted mt-1">{meta}</div>}
        {preview && (
          <div className="mt-3">
            <PreviewButton kind={preview.kind} id={preview.id} label={`Preview ${title}`} withLabel />
          </div>
        )}
      </div>
    </div>
  );
}

function SideColumn({ children }: { children: ReactNode }) {
  return <div className="lg:sticky lg:top-4 space-y-4">{children}</div>;
}

export function AlbumPage() {
  const { id = "" } = useParams();
  const q = useQuery({ queryKey: ["spotify", "album", id], queryFn: () => api.album(id) });
  const selection = useTrackSelection(q.data?.tracks);
  const [dest, setDest] = useState<DestinationValue>(defaultDestination());
  const queue = useQueueRequest();
  useBackdrop({ cover: q.data?.image });
  if (q.isLoading) return <PageLoader />;
  if (q.error || !q.data) return <ErrorBox error={q.error} title="Could not load album" />;
  const a = q.data;
  const inLib = a.tracks.filter((t) => t.status?.in_library).length;
  return (
    <div>
      <DetailHeader
        image={a.image}
        preview={{ kind: "album", id: a.id }}
        kind={a.album_type}
        title={a.name}
        subtitle={artistLinks(a.artists)}
        meta={
          <>
            {year(a.release_date)} · {plural(a.tracks.length, "track")}
            {a.total_discs > 1 && ` · ${a.total_discs} discs`}
            {a.label && ` · ${a.label}`}
            {inLib > 0 && ` · ${inLib} already in library`}
          </>
        }
      />
      <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
        {a.tracks.length ? <TrackChecklist tracks={a.tracks} selection={selection} showDisc /> : <NoTracks />}
        <SideColumn>
          <DestinationPanel value={dest} onChange={setDest} />
          <QueueButton
            count={selection.selected.size}
            pending={queue.isPending}
            disabled={dest.type === "playlist" && !dest.folder.trim()}
            onClick={() =>
              queue.mutate({ kind: "album", spotify_id: a.id, track_ids: [...selection.selected], ...buildDestination(dest) })
            }
          />
        </SideColumn>
      </div>
    </div>
  );
}

export function PlaylistPage() {
  const { id = "" } = useParams();
  const q = useQuery({ queryKey: ["spotify", "playlist", id], queryFn: () => api.playlist(id), retry: false });
  const selection = useTrackSelection(q.data?.tracks);
  const [dest, setDest] = useState<DestinationValue | null>(null);
  const queue = useQueueRequest();
  useBackdrop({ cover: q.data?.image });
  if (q.isLoading) return <PageLoader />;
  if (q.error || !q.data) return <ErrorBox error={q.error} title="Could not load playlist" />;
  const p = q.data;
  const d = dest ?? { ...defaultDestination(p.name), useM3u8: true };
  const totalMs = p.tracks.reduce((n, t) => n + t.duration_ms, 0);
  return (
    <div>
      <DetailHeader
        image={p.image}
        kind="Playlist"
        title={p.name}
        subtitle={p.owner ? `by ${p.owner}` : undefined}
        meta={`${plural(p.tracks.length, "track")} · ${formatDuration(totalMs)}`}
      />
      {p.description && (
        <p className="text-sm text-muted -mt-3 mb-5">{descriptionText(p.description)}</p>
      )}
      <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
        {p.tracks.length ? <TrackChecklist tracks={p.tracks} selection={selection} showAlbum /> : <NoTracks />}
        <SideColumn>
          <DestinationPanel value={d} onChange={setDest} />
          <QueueButton
            count={selection.selected.size}
            pending={queue.isPending}
            disabled={d.type === "playlist" && !d.folder.trim()}
            onClick={() =>
              queue.mutate({ kind: "playlist", spotify_id: p.id, track_ids: [...selection.selected], ...buildDestination(d) })
            }
          />
        </SideColumn>
      </div>
    </div>
  );
}

/** Spotify descriptions may contain HTML entities and links; render plain text only. */
function descriptionText(html: string): string {
  return new DOMParser().parseFromString(html, "text/html").body.textContent ?? "";
}

export function TrackPage() {
  const { id = "" } = useParams();
  const q = useQuery({ queryKey: ["spotify", "track", id], queryFn: () => api.track(id) });
  const [dest, setDest] = useState<DestinationValue>(defaultDestination());
  const queue = useQueueRequest();
  const toast = useToast();
  const qc = useQueryClient();
  const redownload = useMutation({
    mutationFn: (itemId: number) => api.itemAction(itemId, "redownload"),
    onSuccess: () => {
      toast.success("Re-download queued");
      qc.invalidateQueries({ queryKey: ["spotify"] });
    },
    onError: (e) => toast.error(e),
  });
  useBackdrop({ cover: q.data?.album.image });
  if (q.isLoading) return <PageLoader />;
  if (q.error || !q.data) return <ErrorBox error={q.error} title="Could not load track" />;
  const t = q.data;
  const st = t.status;
  return (
    <div>
      <DetailHeader
        image={t.album.image}
        preview={{ kind: "track", id: t.id }}
        kind="Track"
        title={t.name}
        subtitle={artistLinks(t.artists)}
        meta={
          <>
            <Link to={`/album/${t.album.id}`} className="hover:text-accent">
              {t.album.name}
            </Link>{" "}
            · {year(t.album.release_date)} · track {t.track_number}
            {t.disc_number > 1 && `, disc ${t.disc_number}`} · {formatDuration(t.duration_ms)}
            {t.isrc && ` · ISRC ${t.isrc}`}
          </>
        }
      />
      <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
        <GlassCard className="p-4 space-y-3 h-fit">
          <div className="flex items-center gap-2">
            <span className="text-sm text-muted">Status:</span>
            <TrackStatusBadge status={st} />
            {!st?.in_library && !st?.state && <span className="text-sm text-muted">Not in your library</span>}
          </div>
          {st?.path && <div className="text-xs font-mono text-muted break-all">/music/{st.path}</div>}
          {st?.item_id && (
            <Link to={`/queue?item=${st.item_id}`} className="text-sm text-accent hover:underline">
              View queue item #{st.item_id}
            </Link>
          )}
          {st?.item_id && st.state === "completed" && (
            <div>
              <Button variant="secondary" size="sm"  onPress={() => redownload.mutate(st.item_id!)} isDisabled={redownload.isPending}>
                <RefreshCw className="h-3.5 w-3.5" /> Re-download / upgrade
              </Button>
            </div>
          )}
        </GlassCard>
        <SideColumn>
          <DestinationPanel value={dest} onChange={setDest} />
          <QueueButton
            count={1}
            pending={queue.isPending}
            disabled={dest.type === "playlist" && !dest.folder.trim()}
            label={st?.in_library ? "Queue (already in library)" : "Queue track"}
            onClick={() => queue.mutate({ kind: "track", spotify_id: t.id, track_ids: [t.id], ...buildDestination(dest) })}
          />
        </SideColumn>
      </div>
    </div>
  );
}

const CATEGORY_ORDER: { key: ReleaseCategory; label: string }[] = [
  { key: "album", label: "Albums" },
  { key: "ep", label: "EPs" },
  { key: "single", label: "Singles" },
  { key: "compilation", label: "Compilations" },
  { key: "appears_on", label: "Appears on" },
];

export function ArtistPage() {
  const { id = "" } = useParams();
  const q = useQuery({ queryKey: ["spotify", "artist", id], queryFn: () => api.artist(id) });
  const releases = q.data?.releases;
  const initial = useMemo(() => new Set((releases ?? []).filter((r) => r.default_checked).map((r) => r.key)), [releases]);
  const [checked, setChecked] = useState<Set<string> | null>(null);
  const [edition, setEdition] = useState<Record<string, string>>({});
  const [params] = useSearchParams();
  const [monitor, setMonitor] = useState(params.get("monitor") === "1");
  const [dest, setDest] = useState<DestinationValue>(defaultDestination());
  const queue = useQueueRequest();
  useBackdrop({ cover: q.data?.image });
  if (q.isLoading) return <PageLoader />;
  if (q.error || !q.data) return <ErrorBox error={q.error} title="Could not load artist" />;
  const a = q.data;
  const sel = checked ?? initial;
  const toggle = (key: string) => {
    const next = new Set(sel);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    setChecked(next);
  };
  const chosen = (r: Release): AlbumSimple => r.editions.find((e) => e.id === edition[r.key]) ?? r.preferred;
  const selectedReleases = a.releases.filter((r) => sel.has(r.key));
  const trackCount = selectedReleases.reduce((n, r) => n + (chosen(r).total_tracks || 0), 0);
  const submit = () =>
    queue.mutate({
      kind: "artist",
      spotify_id: a.id,
      album_ids: selectedReleases.map((r) => chosen(r).id),
      monitor,
      ...buildDestination(dest),
    });
  return (
    <div>
      <DetailHeader
        image={a.image}
        round
        preview={{ kind: "artist", id: a.id }}
        kind="Artist"
        title={a.name}
        subtitle={a.genres.slice(0, 4).join(", ")}
        meta={
          <span className="flex items-center gap-2">
            {a.followers != null && `${a.followers.toLocaleString()} followers`}
            {a.monitored && (
              <Badge tone="teal">
                <Eye className="h-3 w-3 mr-1" /> Monitored
              </Badge>
            )}
          </span>
        }
      />
      <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
        <div className="space-y-6">
          {CATEGORY_ORDER.map((cat) => {
            const items = a.releases.filter((r) => r.category === cat.key);
            if (!items.length) return null;
            const allOn = items.every((r) => sel.has(r.key));
            return (
              <section key={cat.key}>
                <div className="flex items-center gap-3 mb-2">
                  <h2 className="text-sm font-semibold uppercase tracking-wide text-muted">
                    {cat.label} <span className="text-muted/70">({items.length})</span>
                  </h2>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="text-xs text-accent"
                    onPress={() => {
                      const next = new Set(sel);
                      items.forEach((r) => (allOn ? next.delete(r.key) : next.add(r.key)));
                      setChecked(next);
                    }}
                  >
                    {allOn ? "Uncheck all" : "Check all"}
                  </Button>
                </div>
                <GlassCard className="divide-y divide-separator">
                  {items.map((r) => {
                    const alb = chosen(r);
                    return (
                      <div key={r.key} className={`flex items-center gap-3 p-2.5 ${sel.has(r.key) ? "" : "opacity-60"}`}>
                        <CheckboxField checked={sel.has(r.key)} onChange={() => toggle(r.key)} title={`Select ${alb.name}`} />
                        <Cover url={alb.image} size="h-11 w-11" />
                        <div className="min-w-0 flex-1">
                          <Link to={`/album/${alb.id}`} className="text-foreground hover:text-accent truncate block">
                            {alb.name}
                          </Link>
                          <div className="text-xs text-muted">
                            {year(alb.release_date)} · {plural(alb.total_tracks, "track")}
                            {cat.key === "appears_on" && ` · ${alb.artists.map((x) => x.name).join(", ")}`}
                          </div>
                        </div>
                        {r.editions.length > 1 && (
                          <SelectField
                            label="Choose edition"
                            className="w-56 max-w-[14rem]"
                            value={alb.id}
                            onChange={(v) => setEdition((ed) => ({ ...ed, [r.key]: v }))}
                            options={r.editions.map((e) => ({
                              value: e.id,
                              label: `${e.name} (${year(e.release_date)}, ${e.total_tracks} tr)`,
                            }))}
                          />
                        )}
                      </div>
                    );
                  })}
                </GlassCard>
              </section>
            );
          })}
          {!a.releases.length && <NoTracks />}
        </div>
        <SideColumn>
          <GlassCard className="p-4">
            <Toggle
              checked={monitor}
              onChange={setMonitor}
              label="Monitor this artist"
              description="Automatically queue new albums and EPs as they are released."
            />
          </GlassCard>
          <DestinationPanel value={dest} onChange={setDest} />
          <QueueButton
            count={selectedReleases.length || (monitor ? 1 : 0)}
            pending={queue.isPending}
            disabled={(dest.type === "playlist" && !dest.folder.trim()) || (selectedReleases.length === 0 && !monitor)}
            label={
              selectedReleases.length
                ? `Queue ${plural(selectedReleases.length, "release")} (~${trackCount} tracks)`
                : monitor
                  ? "Start monitoring"
                  : "Select releases"
            }
            onClick={submit}
          />
        </SideColumn>
      </div>
    </div>
  );
}


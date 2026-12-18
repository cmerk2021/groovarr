import { useQuery } from "@tanstack/react-query";
import { Link2, ListMusic } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, type AlbumSimple, type Artist, type Track } from "../api";
import { TrackStatusBadge } from "../components/tracks";
import { GlassCard } from "../components/glass";
import { PreviewButton } from "../components/Preview";
import { Cover, EmptyState, ErrorBox, PageLoader, ProgressBar, SearchInput, Tabs } from "../components/ui";
import { formatDuration, relativeTime, year } from "../lib/format";

type Tab = "artists" | "albums" | "tracks";

export function HomePage() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const [input, setInput] = useState(q);
  const [tab, setTab] = useState<Tab>((params.get("tab") as Tab) || "tracks");
  const navigate = useNavigate();

  useEffect(() => setInput(q), [q]);

  const search = useQuery({
    queryKey: ["search", q],
    queryFn: () => api.search(q),
    enabled: q.trim().length > 0,
    staleTime: 60000,
  });

  useEffect(() => {
    const link = search.data?.link;
    if (link) navigate(`/${link.kind}/${link.id}`, { replace: true });
  }, [search.data, navigate]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const v = input.trim();
    if (!v) return;
    setParams({ q: v, tab });
  };

  const counts = {
    artists: search.data?.artists?.length ?? 0,
    albums: search.data?.albums?.length ?? 0,
    tracks: search.data?.tracks?.length ?? 0,
  };

  return (
    <div>
      <form onSubmit={submit} className={`${q ? "mb-6" : "mt-[12vh] mb-10"} transition-all`}>
        {!q && (
          <div className="text-center mb-6">
            <h1 className="text-3xl font-bold">What do you want to listen to?</h1>
            <p className="text-muted mt-2 text-sm">
              Search Spotify by artist, album or track — or paste a Spotify link (track, album, artist or playlist).
            </p>
          </div>
        )}
        <div className="relative max-w-3xl mx-auto">
          <SearchInput
            large
            autoFocus
            label="Search Spotify"
            placeholder="Search, or paste https://open.spotify.com/… / spotify:album:…"
            value={input}
            onChange={setInput}
            onSubmit={(v) => v.trim() && setParams({ q: v.trim(), tab })}
          />
          {/^(https?:\/\/|spotify:)/.test(input.trim()) && (
            <Link2 className="absolute right-12 top-1/2 -translate-y-1/2 h-5 w-5 text-accent" />
          )}
        </div>
      </form>

      {q ? (
        search.isLoading || search.data?.link ? (
          <PageLoader />
        ) : search.error ? (
          <ErrorBox error={search.error} title="Search failed" />
        ) : (
          <>
            <Tabs
              tabs={[
                { key: "tracks", label: `Tracks (${counts.tracks})` },
                { key: "albums", label: `Albums (${counts.albums})` },
                { key: "artists", label: `Artists (${counts.artists})` },
              ]}
              value={tab}
              onChange={(t) => {
                setTab(t);
                setParams({ q, tab: t }, { replace: true });
              }}
            />
            {tab === "artists" && <ArtistGrid artists={search.data?.artists ?? []} />}
            {tab === "albums" && <AlbumGrid albums={search.data?.albums ?? []} />}
            {tab === "tracks" && <TrackResults tracks={search.data?.tracks ?? []} />}
          </>
        )
      ) : (
        <RecentRequests />
      )}
    </div>
  );
}

function ArtistGrid({ artists }: { artists: Artist[] }) {
  if (!artists.length) return <EmptyState title="No artists found" />;
  return (
    <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
      {artists.map((a) => (
        <Link key={a.id} to={`/artist/${a.id}`} className="block">
          <GlassCard hover className="p-3 text-center h-full">
            <Cover url={a.image} size="w-full aspect-square" rounded="rounded-full" />
            <div className="mt-2 font-medium truncate">{a.name}</div>
            <div className="text-xs text-muted truncate">{a.genres.slice(0, 2).join(", ") || "Artist"}</div>
          </GlassCard>
        </Link>
      ))}
    </div>
  );
}

export function AlbumGrid({ albums }: { albums: AlbumSimple[] }) {
  if (!albums.length) return <EmptyState title="No albums found" />;
  return (
    <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
      {albums.map((a) => (
        <GlassCard key={a.id} hover className="p-3 relative">
          <Link to={`/album/${a.id}`} className="block">
            <Cover url={a.image} size="w-full aspect-square" rounded="rounded-xl" />
            <div className="mt-2 font-medium truncate" title={a.name}>{a.name}</div>
            <div className="text-xs text-muted truncate">
              {a.artists.map((x) => x.name).join(", ")} · {year(a.release_date)} · {a.album_type}
            </div>
          </Link>
          <div className="absolute right-4 top-4 rounded-full bg-background/70">
            <PreviewButton kind="album" id={a.id} label={`Preview ${a.name}`} />
          </div>
        </GlassCard>
      ))}
    </div>
  );
}

function TrackResults({ tracks }: { tracks: Track[] }) {
  if (!tracks.length) return <EmptyState title="No tracks found" />;
  return (
    <GlassCard className="divide-y divide-separator">
      {tracks.map((t) => (
        <div key={t.id} className="flex items-center gap-3 p-3 hover:bg-default/40 smooth-state">
          <Link to={`/track/${t.id}`} className="flex flex-1 min-w-0 items-center gap-3">
            <Cover url={t.album.image} size="h-11 w-11" />
            <div className="min-w-0 flex-1">
              <div className="truncate">{t.name}</div>
              <div className="text-xs text-muted truncate">
                {t.artists.map((a) => a.name).join(", ")} · {t.album.name}
              </div>
            </div>
          </Link>
          <TrackStatusBadge status={t.status} />
          <div className="text-xs text-muted tabular-nums w-12 text-right">{formatDuration(t.duration_ms)}</div>
          <PreviewButton kind="track" id={t.id} label={`Preview ${t.name}`} />
        </div>
      ))}
    </GlassCard>
  );
}

function RecentRequests() {
  const reqs = useQuery({ queryKey: ["requests", "recent"], queryFn: () => api.requests({ limit: 8 }) });
  if (!reqs.data?.requests.length) return null;
  return (
    <div className="max-w-5xl mx-auto">
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-muted">Recent requests</h2>
        <Link to="/queue" className="text-xs text-accent hover:underline">
          Open queue
        </Link>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {reqs.data.requests.map((r) => (
          <Link key={r.id} to={`/queue?request=${r.id}`} className="glass glass-hover rounded-2xl p-3 flex gap-3">
            {r.image_url ? <Cover url={r.image_url} size="h-12 w-12" /> : <ListMusic className="h-12 w-12 text-muted/70" />}
            <div className="min-w-0 flex-1">
              <div className="text-sm text-foreground truncate">{r.title}</div>
              <div className="text-xs text-muted truncate">
                {r.kind} · {relativeTime(r.created_at)}
              </div>
              <div className="flex items-center gap-2 mt-1.5">
                <ProgressBar value={r.total ? (r.done / r.total) * 100 : 0} />
                <span className="text-[11px] text-muted tabular-nums whitespace-nowrap">
                  {r.done}/{r.total}
                </span>
              </div>
            </div>
          </Link>
        ))}
      </div>
    </div>
  );
}

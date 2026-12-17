import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUpCircle, ListMusic, RotateCcw, Search, Trash2 } from "lucide-react";
import { useState } from "react";
import { api, type LibraryTrack } from "../api";
import { useToast } from "../components/toast";
import { Badge, ConfirmButton, EmptyState, ErrorBox, PageHeader, PageLoader, Pager } from "../components/ui";
import { formatDuration, relativeTime } from "../lib/format";
import { useDebounced } from "../lib/hooks";

const LYRICS_TONE = { enhanced: "green", synced: "green", plain: "blue", instrumental: "violet", missing: "slate" } as const;

export function LibraryPage() {
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [lyrics, setLyrics] = useState("");
  const [lossy, setLossy] = useState("");
  const [offset, setOffset] = useState(0);
  const debounced = useDebounced(search, 300);
  const limit = 100;
  const q = useQuery({
    queryKey: ["library", { debounced, status, lyrics, lossy, offset }],
    queryFn: () =>
      api.library({
        q: debounced || undefined,
        status: status || undefined,
        lyrics: lyrics || undefined,
        lossy: lossy === "" ? undefined : lossy === "1",
        limit,
        offset,
      }),
    placeholderData: (prev) => prev,
  });
  const playlists = useQuery({ queryKey: ["playlists"], queryFn: api.playlists });
  const stats = q.data?.stats;
  const reset = () => setOffset(0);
  return (
    <div>
      <PageHeader
        title="Library"
        subtitle={
          stats && (
            <span>
              {stats.total} tracks · {stats.missing} missing · {stats.lossy} from lossy sources · lyrics:{" "}
              {Object.entries(stats.lyrics)
                .map(([k, v]) => `${v} ${k}`)
                .join(", ") || "none"}
            </span>
          )
        }
      />
      <div className="grid gap-6 xl:grid-cols-[1fr_16rem]">
        <div className="space-y-3">
          <div className="flex flex-wrap gap-2">
            <div className="relative w-full sm:w-72">
              <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
              <input
                className="input !pl-8"
                placeholder="Search title, artist, album, path"
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  reset();
                }}
              />
            </div>
            <select className="input !w-auto" value={status} onChange={(e) => { setStatus(e.target.value); reset(); }}>
              <option value="">All files</option>
              <option value="present">Present</option>
              <option value="missing">Missing</option>
            </select>
            <select className="input !w-auto" value={lyrics} onChange={(e) => { setLyrics(e.target.value); reset(); }}>
              <option value="">Any lyrics</option>
              <option value="enhanced">Word-synced lyrics</option>
              <option value="synced">Line-synced lyrics</option>
              <option value="plain">Plain lyrics</option>
              <option value="missing">No lyrics</option>
              <option value="instrumental">Instrumental</option>
            </select>
            <select className="input !w-auto" value={lossy} onChange={(e) => { setLossy(e.target.value); reset(); }}>
              <option value="">Any source</option>
              <option value="0">Lossless sources</option>
              <option value="1">Lossy sources</option>
            </select>
          </div>
          <div className="card">
            {q.isLoading ? (
              <PageLoader />
            ) : q.error || !q.data ? (
              <div className="p-4">
                <ErrorBox error={q.error} />
              </div>
            ) : q.data.tracks.length === 0 ? (
              <EmptyState title="No tracks">
                Tracks Groovarr downloads or finds in /music appear here.
              </EmptyState>
            ) : (
              <div className="overflow-x-auto">
                <table className="table-base">
                  <thead>
                    <tr>
                      <th>Track</th>
                      <th className="hidden md:table-cell">Path</th>
                      <th>File</th>
                      <th className="text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {q.data.tracks.map((t) => (
                      <LibraryRow key={t.id} t={t} />
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
          {q.data && <Pager total={q.data.total} limit={limit} offset={offset} onChange={setOffset} />}
        </div>
        <aside className="card p-4 h-fit">
          <h2 className="label flex items-center gap-1.5">
            <ListMusic className="h-3.5 w-3.5" /> Playlists (.m3u8)
          </h2>
          {playlists.data?.playlists.length ? (
            <ul className="space-y-1.5 text-sm">
              {playlists.data.playlists.map((p) => (
                <li key={p.file} className="flex justify-between gap-2">
                  <span className="truncate text-slate-200" title={`/music/${p.file}`}>
                    {p.name}
                  </span>
                  <span className="text-slate-500 tabular-nums">{p.tracks}</span>
                </li>
              ))}
            </ul>
          ) : (
            <div className="text-sm text-slate-500">No playlists yet.</div>
          )}
        </aside>
      </div>
    </div>
  );
}

function LibraryRow({ t }: { t: LibraryTrack }) {
  const qc = useQueryClient();
  const toast = useToast();
  const done = (msg: string) => () => {
    toast.success(msg);
    for (const k of ["library", "queue", "requests", "status"]) qc.invalidateQueries({ queryKey: [k] });
  };
  const requeue = useMutation({ mutationFn: () => api.requeue(t.id), onSuccess: done("Re-queued"), onError: (e) => toast.error(e) });
  const upgrade = useMutation({ mutationFn: () => api.upgrade(t.id), onSuccess: done("Upgrade queued"), onError: (e) => toast.error(e) });
  const forget = useMutation({
    mutationFn: () => api.forget(t.id),
    onSuccess: done("Forgotten (the file, if any, was not touched)"),
    onError: (e) => toast.error(e),
  });
  return (
    <tr className={t.status === "missing" ? "bg-red-950/20" : ""}>
      <td>
        <div className="text-slate-100">{t.title}</div>
        <div className="text-xs text-slate-400">
          {t.artist} · {t.album} · {formatDuration(t.duration_ms)}
        </div>
      </td>
      <td className="hidden md:table-cell text-xs font-mono text-slate-400 break-all max-w-md">
        {t.path}
        {t.extra_paths.map((p) => (
          <div key={p} className="text-slate-600">
            ↳ {p}
          </div>
        ))}
      </td>
      <td>
        <div className="flex flex-wrap gap-1">
          {t.status === "missing" && (
            <Badge tone="red" title={t.missing_since ? `missing since ${relativeTime(t.missing_since)}` : undefined}>
              missing
            </Badge>
          )}
          <Badge>
            {(t.format ?? "?").toUpperCase()}
            {t.bitrate ? ` ${t.bitrate}k` : ""}
          </Badge>
          {t.lossy_source && <Badge tone="amber">lossy source</Badge>}
          <Badge tone={LYRICS_TONE[t.lyrics_status] ?? "slate"}>lyrics: {t.lyrics_status}</Badge>
          {t.adopted && <Badge tone="teal" title="Found already in /music and adopted">adopted</Badge>}
        </div>
      </td>
      <td>
        <div className="flex justify-end gap-1">
          {t.status === "missing" ? (
            <button className="btn-secondary btn-sm" onClick={() => requeue.mutate()} disabled={requeue.isPending} title="Download it again">
              <RotateCcw className="h-3.5 w-3.5" /> Re-queue
            </button>
          ) : (
            <ConfirmButton confirmLabel="Upgrade?" onConfirm={() => upgrade.mutate()} title="Re-download / upgrade">
              <ArrowUpCircle className="h-3.5 w-3.5" />
            </ConfirmButton>
          )}
          <ConfirmButton confirmLabel="Forget?" onConfirm={() => forget.mutate()} title="Forget (database only)">
            <Trash2 className="h-3.5 w-3.5" />
          </ConfirmButton>
        </div>
      </td>
    </tr>
  );
}

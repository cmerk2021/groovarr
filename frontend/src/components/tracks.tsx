import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FolderOpen, ListPlus, Music2 } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, type NewRequestBody, type Track, type TrackStatus } from "../api";
import { formatDuration } from "../lib/format";
import { useToast } from "./toast";
import { Badge, Field, Spinner, StateBadge, Toggle } from "./ui";

export function TrackStatusBadge({ status }: { status?: TrackStatus }) {
  if (!status) return null;
  if (status.in_library)
    return (
      <Badge tone="green" title={status.path ?? undefined}>
        In library{status.format ? ` · ${status.format.toUpperCase()}` : ""}
      </Badge>
    );
  if (status.library_status === "missing") return <Badge tone="red">Missing from disk</Badge>;
  if (status.state && status.state !== "cancelled") return <StateBadge state={status.state} />;
  return null;
}

export function artistLinks(artists: { id: string | null; name: string }[]) {
  return artists.map((a, i) => (
    <span key={`${a.id}-${i}`}>
      {i > 0 && ", "}
      {a.id ? (
        <Link to={`/artist/${a.id}`} className="hover:text-accent hover:underline" onClick={(e) => e.stopPropagation()}>
          {a.name}
        </Link>
      ) : (
        a.name
      )}
    </span>
  ));
}

const IN_FLIGHT = new Set(["pending", "searching", "matching", "awaiting_approval", "downloading", "processing", "watching"]);

/** A track still worth queuing: not in the library and not already being worked on. */
export function isNeeded(t: Track): boolean {
  return !t.status?.in_library && !(t.status?.state && IN_FLIGHT.has(t.status.state));
}

export function useTrackSelection(tracks: Track[] | undefined) {
  // Default selection: everything not in the library or already queued. Recomputed only when the
  // set of track IDs changes, so live status refreshes don't reset the user's choices.
  const idsKey = (tracks ?? []).map((t) => t.id).join(",");
  const initial = useMemo(
    () => new Set((tracks ?? []).filter(isNeeded).map((t) => t.id)),
    [idsKey], // eslint-disable-line react-hooks/exhaustive-deps
  );
  const [selected, setSelected] = useState<Set<string> | null>(null);
  const sel = selected ?? initial;
  const toggle = (id: string) => {
    const next = new Set(sel);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setSelected(next);
  };
  const setAll = (ids: string[]) => setSelected(new Set(ids));
  return { selected: sel, toggle, setAll };
}

export function TrackChecklist({
  tracks,
  selection,
  showAlbum = false,
  showDisc = false,
}: {
  tracks: Track[];
  selection: ReturnType<typeof useTrackSelection>;
  showAlbum?: boolean;
  showDisc?: boolean;
}) {
  const { selected, toggle, setAll } = selection;
  const multiDisc = showDisc && new Set(tracks.map((t) => t.disc_number)).size > 1;
  let lastDisc = -1;
  return (
    <div className="card overflow-hidden">
      <div className="flex flex-wrap items-center gap-2 px-3 py-2 border-b border-base-700 text-xs">
        <span className="text-slate-400">{selected.size} of {tracks.length} selected</span>
        <div className="flex-1" />
        <button className="btn-ghost btn-sm" onClick={() => setAll(tracks.map((t) => t.id))}>All</button>
        <button className="btn-ghost btn-sm" onClick={() => setAll([])}>None</button>
        <button
          className="btn-ghost btn-sm"
          title="Tracks not in the library and not already queued"
          onClick={() => setAll(tracks.filter(isNeeded).map((t) => t.id))}
        >
          Needed only
        </button>
      </div>
      <div className="overflow-x-auto">
        <table className="table-base">
          <tbody>
            {tracks.map((t, idx) => {
              const discHeader = multiDisc && t.disc_number !== lastDisc;
              lastDisc = t.disc_number;
              return [
                discHeader ? (
                  <tr key={`disc-${t.disc_number}`}>
                    <td colSpan={6} className="bg-base-850 text-xs font-semibold text-slate-400">Disc {t.disc_number}</td>
                  </tr>
                ) : null,
                <tr
                  key={t.id}
                  className={`cursor-pointer hover:bg-base-850 ${selected.has(t.id) ? "" : "opacity-60"}`}
                  onClick={() => toggle(t.id)}
                >
                  <td className="w-8">
                    <input
                      type="checkbox"
                      className="accent-[#35c5a4]"
                      checked={selected.has(t.id)}
                      onChange={() => toggle(t.id)}
                      onClick={(e) => e.stopPropagation()}
                    />
                  </td>
                  <td className="w-10 text-slate-500 tabular-nums">{showAlbum ? idx + 1 : t.track_number}</td>
                  <td>
                    <div className="text-slate-100">
                      <Link to={`/track/${t.id}`} onClick={(e) => e.stopPropagation()} className="hover:text-accent">
                        {t.name}
                      </Link>
                      {t.explicit && <span className="ml-1.5 chip bg-base-700 text-slate-400">E</span>}
                    </div>
                    <div className="text-xs text-slate-400">{artistLinks(t.artists)}</div>
                  </td>
                  {showAlbum && (
                    <td className="hidden md:table-cell text-slate-400 text-xs">
                      <Link to={`/album/${t.album.id}`} onClick={(e) => e.stopPropagation()} className="hover:text-accent">
                        {t.album.name}
                      </Link>
                    </td>
                  )}
                  <td className="w-16 text-slate-400 tabular-nums text-right">{formatDuration(t.duration_ms)}</td>
                  <td className="w-44 text-right">
                    <TrackStatusBadge status={t.status} />
                  </td>
                </tr>,
              ];
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export interface DestinationValue {
  type: "default" | "playlist";
  folder: string;
  m3u8: string;
  useM3u8: boolean;
  copy: boolean;
}

export function defaultDestination(suggestedName = ""): DestinationValue {
  return { type: "default", folder: suggestedName, m3u8: suggestedName, useM3u8: false, copy: false };
}

export function DestinationPanel({
  value,
  onChange,
}: {
  value: DestinationValue;
  onChange: (v: DestinationValue) => void;
}) {
  const playlists = useQuery({ queryKey: ["playlists"], queryFn: api.playlists, staleTime: 60000 });
  const set = (patch: Partial<DestinationValue>) => onChange({ ...value, ...patch });
  const existing = playlists.data?.playlists.find((p) => p.name.toLowerCase() === value.m3u8.trim().toLowerCase());
  return (
    <div className="card p-4 space-y-4">
      <div className="font-semibold text-slate-100 flex items-center gap-2">
        <FolderOpen className="h-4 w-4 text-accent" /> Destination
      </div>
      <div className="space-y-2">
        <label className="flex items-start gap-2 text-sm cursor-pointer">
          <input type="radio" className="mt-1 accent-[#35c5a4]" checked={value.type === "default"} onChange={() => set({ type: "default" })} />
          <span>
            <span className="text-slate-200">Default library layout</span>
            <span className="block text-xs text-slate-500">Album Artist / Album / NN Title</span>
          </span>
        </label>
        <label className="flex items-start gap-2 text-sm cursor-pointer">
          <input type="radio" className="mt-1 accent-[#35c5a4]" checked={value.type === "playlist"} onChange={() => set({ type: "playlist" })} />
          <span>
            <span className="text-slate-200">Playlist folder</span>
            <span className="block text-xs text-slate-500">New downloads live only in /music/&lt;folder&gt;/</span>
          </span>
        </label>
        {value.type === "playlist" && (
          <div className="pl-6 space-y-3">
            <Field label="Folder name">
              <input className="input" value={value.folder} onChange={(e) => set({ folder: e.target.value })} placeholder="My Playlist" />
            </Field>
            <Toggle
              checked={value.copy}
              onChange={(v) => set({ copy: v })}
              label="Copy into folder"
              description="Tracks already in your library elsewhere are hard-linked (or copied) into this folder. Off: they're only referenced from the .m3u8."
            />
          </div>
        )}
      </div>
      <div className="space-y-2 border-t border-base-700 pt-3">
        <Toggle
          checked={value.useM3u8}
          onChange={(v) => set({ useM3u8: v })}
          label="Add to an .m3u8 playlist"
          description="Saved as /music/<name>.m3u8 with relative paths; Navidrome imports it."
        />
        {value.useM3u8 && (
          <div className="pl-12">
            <input
              className="input"
              list="m3u8-options"
              value={value.m3u8}
              onChange={(e) => set({ m3u8: e.target.value })}
              placeholder="Playlist name"
            />
            <datalist id="m3u8-options">
              {playlists.data?.playlists.map((p) => (
                <option key={p.file} value={p.name}>{`${p.tracks} tracks`}</option>
              ))}
            </datalist>
            <div className="help">
              {value.m3u8.trim()
                ? existing
                  ? `Appends to existing ${existing.file} (${existing.tracks} tracks).`
                  : `Creates ${value.m3u8.trim()}.m3u8.`
                : "Pick an existing playlist or type a new name."}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export function useQueueRequest() {
  const toast = useToast();
  const qc = useQueryClient();
  const navigate = useNavigate();
  return useMutation({
    mutationFn: (body: NewRequestBody) => api.createRequest(body),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["spotify"] });
      qc.invalidateQueries({ queryKey: ["requests"] });
      qc.invalidateQueries({ queryKey: ["queue"] });
      qc.invalidateQueries({ queryKey: ["status"] });
      const skipped = res.skipped_in_queue ?? 0;
      const skippedNote = skipped ? ` (${skipped} already in the queue, not added twice)` : "";
      if (res.request) {
        toast.success(
          `Queued ${res.request.total} track${res.request.total === 1 ? "" : "s"} from "${res.request.title}"${skippedNote}`,
        );
        navigate(`/queue?request=${res.request.id}`);
      } else if (res.monitored) {
        toast.success(`Artist is now monitored for new releases${skippedNote}`);
      } else if (skipped) {
        toast.success(`All ${skipped} selected track${skipped === 1 ? " is" : "s are"} already in the queue`);
      }
    },
    onError: (e) => toast.error(e),
  });
}

export function buildDestination(d: DestinationValue): Pick<NewRequestBody, "destination" | "m3u8" | "copy_into_folder"> {
  return {
    destination: d.type === "playlist" ? { type: "playlist", playlist_folder: d.folder.trim() } : { type: "default" },
    m3u8: d.useM3u8 && d.m3u8.trim() ? d.m3u8.trim() : null,
    copy_into_folder: d.type === "playlist" && d.copy,
  };
}

export function QueueButton({
  count,
  pending,
  disabled,
  onClick,
  label,
}: {
  count: number;
  pending: boolean;
  disabled?: boolean;
  onClick: () => void;
  label?: string;
}) {
  return (
    <button className="btn-primary w-full py-2" disabled={pending || disabled || count === 0} onClick={onClick}>
      {pending ? <Spinner /> : <ListPlus className="h-4 w-4" />}
      {label ?? `Queue ${count} track${count === 1 ? "" : "s"}`}
    </button>
  );
}

export function NoTracks() {
  return (
    <div className="flex items-center gap-2 text-sm text-slate-500 p-4">
      <Music2 className="h-4 w-4" /> No tracks.
    </div>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  ChevronRight,
  Disc,
  Disc3,
  ExternalLink,
  File,
  FileAudio,
  FileImage,
  FileText,
  Folder,
  FolderTree,
  HardDrive,
  ListMusic,
  MicVocal,
  RefreshCw,
  Search,
  Trash2,
  User,
} from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, fileUrl, type FileEntry, type FolderUsage } from "../api";
import { useToast } from "../components/toast";
import { Badge, Drawer, EmptyState, ErrorBox, Modal, PageHeader, PageLoader, Spinner } from "../components/ui";
import { absoluteTime, formatBytes, formatSeconds, plural, relativeTime } from "../lib/format";

// Validated for the dark surface (see dataviz palette check): library vs. everything else on the disk.
/** formatBytes, but 0 reads as "0 B" rather than a dash. */
const bytes = (n: number | null | undefined) => (n ? formatBytes(n) : "0 B");

const LIBRARY_COLOR = "#2bb091";
const OTHER_COLOR = "#64748b";

const ICONS: Record<string, { icon: typeof File; cls: string }> = {
  artist: { icon: User, cls: "text-sky-300" },
  album: { icon: Disc3, cls: "text-accent" },
  disc: { icon: Disc, cls: "text-teal-300" },
  playlist: { icon: ListMusic, cls: "text-violet-300" },
  folder: { icon: Folder, cls: "text-slate-400" },
  audio: { icon: FileAudio, cls: "text-slate-300" },
  lyrics: { icon: MicVocal, cls: "text-amber-300" },
  image: { icon: FileImage, cls: "text-pink-300" },
  text: { icon: FileText, cls: "text-slate-400" },
  other: { icon: File, cls: "text-slate-500" },
};

type Viewer = { mode: "lyrics" | "text" | "image" | "metadata"; entry: FileEntry } | null;

function viewerFor(e: FileEntry): Viewer {
  switch (e.kind) {
    case "audio":
      return { mode: "metadata", entry: e };
    case "image":
      return { mode: "image", entry: e };
    case "lyrics":
      return { mode: "lyrics", entry: e };
    case "playlist":
    case "text":
      return { mode: "text", entry: e };
    default:
      return null;
  }
}

function ancestors(path: string): string[] {
  const parts = path.split("/");
  return parts.map((_, i) => parts.slice(0, i + 1).join("/"));
}

export function FilesPage() {
  const qc = useQueryClient();
  const toast = useToast();
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [filter, setFilter] = useState("");
  const [viewer, setViewer] = useState<Viewer>(null);
  const [toDelete, setToDelete] = useState<FileEntry | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const toggle = (path: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });

  const reveal = (path: string) => {
    setFilter("");
    setExpanded((prev) => new Set([...prev, ...ancestors(path)]));
    setTimeout(() => document.getElementById(`file-row:${path}`)?.scrollIntoView({ behavior: "smooth", block: "center" }), 250);
  };

  const refresh = async () => {
    setRefreshing(true);
    try {
      await api.filesUsage("", true);
      await qc.invalidateQueries({ queryKey: ["files"] });
    } catch (e) {
      toast.error(e);
    } finally {
      setRefreshing(false);
    }
  };

  const onDeleted = (path: string) => {
    setExpanded((prev) => new Set([...prev].filter((p) => p !== path && !p.startsWith(path + "/"))));
    if (viewer && (viewer.entry.path === path || viewer.entry.path.startsWith(path + "/"))) setViewer(null);
    // drop cached queries for anything inside the deleted path so they don't refetch into a 404
    qc.removeQueries({
      predicate: (q) => {
        const p = q.queryKey[0] === "files" ? q.queryKey[2] : undefined;
        return typeof p === "string" && p !== "" && (p === path || p.startsWith(path + "/"));
      },
    });
    for (const k of ["files", "library", "status", "playlists"]) qc.invalidateQueries({ queryKey: [k] });
  };

  return (
    <div>
      <PageHeader
        title="Files"
        subtitle="Browse, inspect and clean up the files in your music library."
        actions={
          <button className="btn-secondary" onClick={refresh} disabled={refreshing} title="Rescan folder sizes">
            <RefreshCw className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`} /> Refresh
          </button>
        }
      />
      <div className="grid gap-6 xl:grid-cols-[1fr_20rem]">
        <div className="space-y-3 min-w-0">
          <div className="relative w-full sm:w-72">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
            <input
              className="input !pl-8"
              placeholder="Filter top-level folders"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
          </div>
          <div className="card py-1">
            <DirChildren
              path=""
              depth={0}
              filter={filter}
              expanded={expanded}
              onToggle={toggle}
              onOpen={(e) => setViewer(viewerFor(e))}
              onDelete={setToDelete}
            />
          </div>
        </div>
        <DiskPanel onReveal={reveal} />
      </div>

      {viewer?.mode === "image" && <ImageViewer entry={viewer.entry} onClose={() => setViewer(null)} />}
      {(viewer?.mode === "lyrics" || viewer?.mode === "text") && (
        <TextViewer entry={viewer.entry} lyrics={viewer.mode === "lyrics"} onClose={() => setViewer(null)} />
      )}
      {viewer?.mode === "metadata" && <MetadataDrawer entry={viewer.entry} onClose={() => setViewer(null)} />}
      {toDelete && <DeleteDialog entry={toDelete} onClose={() => setToDelete(null)} onDeleted={onDeleted} />}
    </div>
  );
}

// ---------------------------------------------------------------- tree

interface TreeProps {
  expanded: Set<string>;
  onToggle: (path: string) => void;
  onOpen: (e: FileEntry) => void;
  onDelete: (e: FileEntry) => void;
}

function DirChildren({ path, depth, filter = "", ...props }: TreeProps & { path: string; depth: number; filter?: string }) {
  const q = useQuery({ queryKey: ["files", "list", path], queryFn: () => api.filesList(path) });
  const entries = useMemo(() => {
    const all = q.data?.entries ?? [];
    const f = filter.trim().toLowerCase();
    return f ? all.filter((e) => e.name.toLowerCase().includes(f)) : all;
  }, [q.data, filter]);
  const indent = { paddingLeft: `${depth * 1.25 + 0.75}rem` };

  if (q.isLoading)
    return (
      <div className="py-2 text-sm text-slate-500 flex items-center gap-2" style={indent}>
        <Spinner /> Loading…
      </div>
    );
  if (q.error)
    return (
      <div className="p-2" style={indent}>
        <ErrorBox error={q.error} title="Could not read folder" />
      </div>
    );
  if (entries.length === 0) {
    if (depth === 0)
      return (
        <EmptyState title={filter ? "No matching folders" : "Your music folder is empty"}>
          {filter ? "Try a different filter." : "Downloaded albums will appear here."}
        </EmptyState>
      );
    return (
      <div className="py-1.5 text-xs italic text-slate-500" style={indent}>
        Empty folder
      </div>
    );
  }
  return (
    <ul role={depth === 0 ? "tree" : "group"}>
      {entries.map((e) => (
        <li key={e.path} role="treeitem" aria-expanded={e.type === "dir" ? props.expanded.has(e.path) : undefined}>
          <EntryRow entry={e} depth={depth} {...props} />
          {e.type === "dir" && props.expanded.has(e.path) && <DirChildren path={e.path} depth={depth + 1} {...props} />}
        </li>
      ))}
    </ul>
  );
}

function EntryRow({ entry: e, depth, expanded, onToggle, onOpen, onDelete }: TreeProps & { entry: FileEntry; depth: number }) {
  const isDir = e.type === "dir";
  const open = isDir && expanded.has(e.path);
  const viewable = isDir || viewerFor(e) !== null;
  const { icon: Icon, cls } = ICONS[e.kind] ?? ICONS.other;
  return (
    <div
      id={`file-row:${e.path}`}
      className="group flex items-center gap-2 pr-2 hover:bg-base-800/70 rounded-md mx-1"
      style={{ paddingLeft: `${depth * 1.25 + 0.25}rem` }}
    >
      <button
        type="button"
        className={`flex flex-1 min-w-0 items-center gap-2 py-1.5 text-left text-sm ${viewable ? "" : "cursor-default"}`}
        onClick={() => (isDir ? onToggle(e.path) : onOpen(e))}
        title={isDir ? e.path : viewable ? `Open ${e.name}` : e.name}
      >
        <ChevronRight
          className={`h-3.5 w-3.5 shrink-0 text-slate-500 transition-transform ${open ? "rotate-90" : ""} ${isDir ? "" : "invisible"}`}
        />
        <Icon className={`h-4 w-4 shrink-0 ${cls}`} />
        <span className={`truncate ${isDir ? "text-slate-100" : "text-slate-300"}`}>{e.name}</span>
        {e.kind === "audio" && !e.library && (
          <Badge title="This file is not tracked in Groovarr's library database">untracked</Badge>
        )}
        {e.library && !e.library.primary && (
          <Badge tone="violet" title="Hardlinked copy of a library track">
            linked copy
          </Badge>
        )}
      </button>
      {isDir && e.files != null && (
        <span className="hidden sm:inline text-xs text-slate-500 tabular-nums whitespace-nowrap">{plural(e.files, "file")}</span>
      )}
      <span className="w-16 text-right text-xs text-slate-400 tabular-nums whitespace-nowrap">
        {e.size == null ? "" : bytes(e.size)}
      </span>
      <button
        type="button"
        className="btn-ghost btn-sm [@media(hover:hover)]:opacity-0 group-hover:opacity-100 focus-visible:opacity-100 hover:!text-red-400"
        onClick={() => onDelete(e)}
        title={`Delete ${isDir ? "folder" : "file"}`}
        aria-label={`Delete ${e.name}`}
      >
        <Trash2 className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}

// ---------------------------------------------------------------- disk panel

function DiskPanel({ onReveal }: { onReveal: (path: string) => void }) {
  const [path, setPath] = useState("");
  const [showAll, setShowAll] = useState(false);
  const q = useQuery({
    queryKey: ["files", "usage", path],
    queryFn: () => api.filesUsage(path),
    placeholderData: (prev) => prev,
  });
  const u = q.data;
  const drill = (p: string) => {
    setPath(p);
    setShowAll(false);
  };

  return (
    <aside className="space-y-4 h-fit xl:sticky xl:top-0">
      <section className="card p-4">
        <h2 className="label flex items-center gap-1.5">
          <HardDrive className="h-3.5 w-3.5" /> Disk usage
        </h2>
        {q.isLoading ? (
          <Spinner />
        ) : q.error ? (
          <ErrorBox error={q.error} />
        ) : u?.disk ? (
          <DiskMeter disk={u.disk} libraryBytes={u.library.bytes} libraryFiles={u.library.files} />
        ) : (
          <div className="text-sm text-slate-500">Disk information unavailable.</div>
        )}
      </section>

      <section className="card p-4">
        <div className="flex items-center gap-2 mb-2">
          {path && (
            <button className="btn-ghost btn-sm !px-1" onClick={() => drill(path.split("/").slice(0, -1).join("/"))} aria-label="Back">
              <ArrowLeft className="h-4 w-4" />
            </button>
          )}
          <h2 className="label !mb-0 truncate" title={path || undefined}>
            {path ? `Inside ${path.split("/").pop()}` : "Largest folders"}
          </h2>
          {u && path && <span className="ml-auto text-xs text-slate-400 tabular-nums">{formatBytes(u.folder.bytes)}</span>}
        </div>
        {u && <FolderBars u={u.children} total={u.folder.bytes} showAll={showAll} onDrill={drill} onReveal={onReveal} />}
        {u && u.children.length > 12 && (
          <button className="btn-ghost btn-sm mt-2 w-full" onClick={() => setShowAll(!showAll)}>
            {showAll ? "Show fewer" : `Show all ${u.children.length}`}
          </button>
        )}
        {u && (
          <div className="mt-3 text-[11px] text-slate-500" title={absoluteTime(u.scanned_at)}>
            Sizes scanned {relativeTime(u.scanned_at)} ({u.scan_seconds.toFixed(1)}s)
          </div>
        )}
      </section>
    </aside>
  );
}

function DiskMeter({
  disk,
  libraryBytes,
  libraryFiles,
}: {
  disk: { total: number; used: number; free: number; percent_used: number };
  libraryBytes: number;
  libraryFiles: number;
}) {
  const lib = Math.min(libraryBytes, disk.used);
  const other = Math.max(0, disk.used - lib);
  const pct = (n: number) => (disk.total ? (n / disk.total) * 100 : 0);
  const fmtPct = (n: number) => {
    const p = pct(n);
    return p > 0 && p < 0.1 ? "<0.1%" : `${p.toFixed(1)}%`;
  };
  const segments = [
    { key: "lib", label: "Music library", value: lib, color: LIBRARY_COLOR, note: plural(libraryFiles, "file") },
    { key: "other", label: "Other files", value: other, color: OTHER_COLOR, note: "not in /music" },
    { key: "free", label: "Free", value: disk.free, color: null, note: null },
  ];
  return (
    <div>
      <div className="flex items-baseline gap-2">
        <span className="text-2xl font-semibold text-slate-100 tabular-nums">{disk.percent_used.toFixed(1)}%</span>
        <span className="text-sm text-slate-400">used</span>
      </div>
      <div className="text-xs text-slate-400 mb-3">
        {formatBytes(disk.free)} free of {formatBytes(disk.total)}
      </div>
      <div
        className="flex h-3 w-full gap-[2px] rounded bg-base-700 overflow-hidden"
        role="img"
        aria-label={`Music library ${fmtPct(lib)}, other files ${fmtPct(other)}, free ${fmtPct(disk.free)} of the disk`}
      >
        {segments
          .filter((s) => s.color && s.value > 0)
          .map((s) => (
            <div
              key={s.key}
              className="h-full rounded-[4px] min-w-[3px] transition-all hover:brightness-125"
              style={{ width: `${pct(s.value)}%`, backgroundColor: s.color! }}
              title={`${s.label}: ${formatBytes(s.value)} (${fmtPct(s.value)})`}
            />
          ))}
      </div>
      <ul className="mt-3 space-y-1.5 text-sm">
        {segments.map((s) => (
          <li key={s.key} className="flex items-center gap-2" title={s.note ?? undefined}>
            <span
              className={`h-2.5 w-2.5 rounded-sm shrink-0 ${s.color ? "" : "bg-base-700 ring-1 ring-base-600"}`}
              style={s.color ? { backgroundColor: s.color } : undefined}
            />
            <span className="text-slate-300">{s.label}</span>
            <span className="ml-auto tabular-nums text-slate-200">{formatBytes(s.value)}</span>
            <span className="w-12 text-right tabular-nums text-xs text-slate-500">{fmtPct(s.value)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function FolderBars({
  u,
  total,
  showAll,
  onDrill,
  onReveal,
}: {
  u: FolderUsage[];
  total: number;
  showAll: boolean;
  onDrill: (path: string) => void;
  onReveal: (path: string) => void;
}) {
  if (u.length === 0) return <div className="text-sm text-slate-500">No sub-folders.</div>;
  const max = u[0]?.bytes || 1;
  const shown = showAll ? u : u.slice(0, 12);
  return (
    <ul className="space-y-1">
      {shown.map((f) => {
        const canDrill = f.kind === "artist" || f.kind === "playlist" || f.kind === "album";
        const share = total ? ((f.bytes / total) * 100).toFixed(1) : "0";
        const { icon: Icon, cls } = ICONS[f.kind] ?? ICONS.folder;
        return (
          <li key={f.path}>
            <div className="group flex items-center gap-1">
              <button
                type="button"
                className="flex-1 min-w-0 rounded px-1.5 py-1 text-left hover:bg-base-800"
                onClick={() => (canDrill ? onDrill(f.path) : onReveal(f.path))}
                title={`${f.path}\n${formatBytes(f.bytes)} · ${plural(f.files, "file")} · ${share}% of this folder`}
              >
                <div className="flex items-center gap-1.5 text-sm">
                  <Icon className={`h-3.5 w-3.5 shrink-0 ${cls}`} />
                  <span className="truncate text-slate-200">{f.name}</span>
                  <span className="ml-auto pl-2 text-xs tabular-nums text-slate-400 whitespace-nowrap">{formatBytes(f.bytes)}</span>
                </div>
                <div className="mt-1 h-1.5 w-full">
                  <div
                    className="h-full rounded-[4px]"
                    style={{ width: `${Math.max(1, (f.bytes / max) * 100)}%`, backgroundColor: LIBRARY_COLOR }}
                  />
                </div>
              </button>
              <button
                type="button"
                className="btn-ghost btn-sm !px-1 [@media(hover:hover)]:opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
                onClick={() => onReveal(f.path)}
                title="Show in file tree"
                aria-label={`Show ${f.name} in file tree`}
              >
                <FolderTree className="h-3.5 w-3.5" />
              </button>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

// ---------------------------------------------------------------- viewers

function ImageViewer({ entry, onClose }: { entry: FileEntry; onClose: () => void }) {
  const [dims, setDims] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const src = fileUrl.raw(entry.path, Math.round(entry.mtime));
  return (
    <Modal open onClose={onClose} title={entry.name} wide>
      <div className="flex justify-center rounded-md bg-base-950 p-2">
        {failed ? (
          <div className="py-16 text-sm text-slate-500">This image could not be displayed.</div>
        ) : (
          <img
            src={src}
            alt={entry.name}
            className="max-h-[70vh] max-w-full object-contain"
            onLoad={(ev) => setDims(`${ev.currentTarget.naturalWidth} × ${ev.currentTarget.naturalHeight}`)}
            onError={() => setFailed(true)}
          />
        )}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-slate-400">
        <span className="font-mono break-all">{entry.path}</span>
        <span className="ml-auto tabular-nums">
          {dims && `${dims} px · `}
          {formatBytes(entry.size)}
        </span>
        <a href={src} target="_blank" rel="noreferrer" className="btn-ghost btn-sm">
          <ExternalLink className="h-3.5 w-3.5" /> Open
        </a>
      </div>
    </Modal>
  );
}

const LRC_WORD_TIME = /<\d{1,3}:\d{2}(?:[.:]\d{1,3})?>/g; // Enhanced LRC inline word stamps
const LRC_TIME = /\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]/g;
const LRC_META = /^\[(ar|ti|al|au|by|length|offset|re|ve|#):\s*(.*)\]$/i;

interface LyricLine {
  time: string | null;
  text: string;
}

function parseLrc(content: string): { meta: [string, string][]; lines: LyricLine[]; synced: boolean; wordSynced: boolean } {
  const meta: [string, string][] = [];
  const lines: LyricLine[] = [];
  let synced = false;
  const wordSynced = new RegExp(LRC_WORD_TIME.source).test(content);
  for (const raw of content.split(/\r?\n/)) {
    const line = raw.trim();
    const m = line.match(LRC_META);
    if (m) {
      if (m[2]) meta.push([m[1].toLowerCase(), m[2]]);
      continue;
    }
    const times = [...line.matchAll(LRC_TIME)];
    const text = line.replace(LRC_TIME, "").replace(LRC_WORD_TIME, "").replace(/\s{2,}/g, " ").trim();
    if (times.length) {
      synced = true;
      for (const t of times) lines.push({ time: `${t[1].padStart(2, "0")}:${t[2]}`, text });
    } else lines.push({ time: null, text });
  }
  while (lines.length && !lines[lines.length - 1].text) lines.pop();
  return { meta, lines, synced, wordSynced };
}

const META_LABELS: Record<string, string> = { ar: "Artist", ti: "Title", al: "Album", au: "Author", by: "LRC by", length: "Length" };

function TextViewer({ entry, lyrics, onClose }: { entry: FileEntry; lyrics: boolean; onClose: () => void }) {
  const q = useQuery({ queryKey: ["files", "text", entry.path, entry.mtime], queryFn: () => api.fileText(entry.path) });
  const parsed = useMemo(() => (lyrics && q.data ? parseLrc(q.data.content) : null), [lyrics, q.data]);
  return (
    <Modal
      open
      onClose={onClose}
      wide={!lyrics}
      title={
        <span className="flex items-center gap-2">
          {lyrics ? <MicVocal className="h-4 w-4 text-amber-300" /> : <FileText className="h-4 w-4 text-slate-400" />}
          <span className="truncate">{entry.name}</span>
          {parsed && <Badge tone={parsed.synced ? "green" : "blue"}>
              {parsed.wordSynced ? "word-synced" : parsed.synced ? "synced" : "plain"}
            </Badge>}
        </span>
      }
    >
      {q.isLoading ? (
        <PageLoader />
      ) : q.error || !q.data ? (
        <ErrorBox error={q.error ?? "No data"} />
      ) : parsed ? (
        <div>
          {parsed.meta.length > 0 && (
            <div className="mb-3 flex flex-wrap gap-1.5">
              {parsed.meta
                .filter(([k]) => META_LABELS[k])
                .map(([k, v]) => (
                  <Badge key={k}>
                    {META_LABELS[k]}: {v}
                  </Badge>
                ))}
            </div>
          )}
          <div className="max-h-[60vh] overflow-y-auto rounded-md bg-base-950 p-3">
            {parsed.lines.length === 0 ? (
              <div className="text-sm text-slate-500">This lyrics file is empty.</div>
            ) : (
              <table className="text-sm">
                <tbody>
                  {parsed.lines.map((l, i) => (
                    <tr key={i}>
                      {parsed.synced && (
                        <td className="pr-4 align-top font-mono text-xs text-slate-500 tabular-nums select-none leading-6">
                          {l.time ?? ""}
                        </td>
                      )}
                      <td className={`leading-6 ${l.text ? "text-slate-200" : "h-4"}`}>{l.text}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      ) : (
        <pre className="max-h-[65vh] overflow-auto rounded-md bg-base-950 p-3 text-xs text-slate-300 whitespace-pre-wrap break-all">
          {q.data.content}
        </pre>
      )}
      {q.data?.truncated && <div className="help">Only the first 1 MB is shown.</div>}
    </Modal>
  );
}

function Stat({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <div className="text-[11px] uppercase tracking-wide text-slate-500">{label}</div>
      <div className="text-sm text-slate-200 tabular-nums">{children ?? "–"}</div>
    </div>
  );
}

function MetadataDrawer({ entry, onClose }: { entry: FileEntry; onClose: () => void }) {
  const q = useQuery({ queryKey: ["files", "metadata", entry.path, entry.mtime], queryFn: () => api.fileMetadata(entry.path) });
  const [coverOk, setCoverOk] = useState(true);
  const [showLyrics, setShowLyrics] = useState(false);
  const m = q.data;
  const s = m?.stream;
  const info = m?.info;
  return (
    <Drawer
      open
      onClose={onClose}
      title={
        <span className="flex items-center gap-2">
          <FileAudio className="h-4 w-4 text-slate-300" /> {entry.name}
        </span>
      }
    >
      {q.isLoading ? (
        <PageLoader />
      ) : q.error || !m ? (
        <ErrorBox error={q.error ?? "No data"} />
      ) : (
        <div className="space-y-6">
          <div className="flex gap-4">
            {m.pictures > 0 && coverOk ? (
              <img
                src={fileUrl.embeddedCover(m.path)}
                alt="Embedded cover"
                className="h-32 w-32 rounded object-cover bg-base-800 shrink-0"
                onError={() => setCoverOk(false)}
              />
            ) : (
              <div className="h-32 w-32 rounded bg-base-800 shrink-0 flex items-center justify-center text-xs text-slate-500 text-center p-2">
                No embedded cover
              </div>
            )}
            <div className="min-w-0 space-y-1">
              <div className="text-lg font-semibold text-slate-100 break-words">
                {m.tags.find((t) => t.key === "Title" || t.key === "TITLE")?.value ?? m.name}
              </div>
              <div className="text-sm text-slate-400">
                {m.tags.find((t) => t.key === "Artist" || t.key === "ARTIST")?.value}
              </div>
              <div className="text-xs font-mono text-slate-500 break-all">{m.path}</div>
              <div className="flex flex-wrap gap-1 pt-1">
                {s && <Badge tone={s.lossless ? "green" : "slate"}>{s.codec.toUpperCase()}</Badge>}
                {m.library ? (
                  <Badge tone="teal">in library</Badge>
                ) : (
                  <Badge title="This file is not tracked in Groovarr's library database">untracked</Badge>
                )}
                {m.library?.lossy_source && <Badge tone="amber">lossy source</Badge>}
                {m.lyrics && <Badge tone="blue">embedded lyrics</Badge>}
              </div>
            </div>
          </div>

          {(m.error || m.probe_error) && (
            <div className="flex gap-2 text-sm text-amber-300">
              <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
              <span>{m.error ?? m.probe_error}</span>
            </div>
          )}

          <section>
            <h3 className="label">File</h3>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <Stat label="Duration">{formatSeconds(Math.round(s?.duration ?? info?.duration ?? 0)) }</Stat>
              <Stat label="Bitrate">{(s?.bitrate ?? info?.bitrate) ? `${s?.bitrate ?? info?.bitrate} kbps` : null}</Stat>
              <Stat label="Sample rate">
                {(s?.sample_rate ?? info?.sample_rate) ? `${((s?.sample_rate ?? info?.sample_rate)! / 1000).toFixed(1)} kHz` : null}
              </Stat>
              <Stat label="Bit depth">{(s?.bits ?? info?.bits) ? `${s?.bits ?? info?.bits}-bit` : null}</Stat>
              <Stat label="Channels">{s?.channels ?? info?.channels}</Stat>
              <Stat label="Container">{s?.format ?? m.name.split(".").pop()?.toUpperCase()}</Stat>
              <Stat label="Size">{formatBytes(m.size)}</Stat>
              <Stat label="Modified">{absoluteTime(m.mtime)}</Stat>
            </div>
          </section>

          <section>
            <h3 className="label">Tags ({m.tags.length})</h3>
            {m.tags.length === 0 ? (
              <div className="text-sm text-slate-500">No tags.</div>
            ) : (
              <div className="card overflow-hidden">
                <table className="table-base">
                  <tbody>
                    {m.tags.map((t) => (
                      <tr key={t.key}>
                        <td className="w-40 text-xs font-medium text-slate-400 align-top break-all">{t.key}</td>
                        <td className="text-slate-200 break-words whitespace-pre-wrap">{t.value}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {m.lyrics && (
            <section>
              <button className="label hover:text-slate-200 flex items-center gap-1" onClick={() => setShowLyrics(!showLyrics)}>
                <ChevronRight className={`h-3.5 w-3.5 transition-transform ${showLyrics ? "rotate-90" : ""}`} /> Embedded lyrics
              </button>
              {showLyrics && (
                <pre className="max-h-80 overflow-auto rounded-md bg-base-950 p-3 text-xs text-slate-300 whitespace-pre-wrap">
                  {m.lyrics}
                </pre>
              )}
            </section>
          )}

          <section>
            <h3 className="label">Groovarr library</h3>
            {m.library ? (
              <div className="grid grid-cols-2 gap-3">
                <Stat label="Album">{m.library.album}</Stat>
                <Stat label="Album artist">{m.library.album_artist}</Stat>
                <Stat label="Lyrics">{m.library.lyrics_status}</Stat>
                <Stat label="Added">{m.library.added_at ? relativeTime(m.library.added_at) : null}</Stat>
                <div className="col-span-2">
                  <Link to={`/track/${m.library.spotify_track_id}`} className="btn-secondary btn-sm" onClick={onClose}>
                    <ExternalLink className="h-3.5 w-3.5" /> Open track page
                  </Link>
                  {m.library.path !== m.path && (
                    <div className="help">
                      Linked copy of <span className="font-mono">{m.library.path}</span>
                    </div>
                  )}
                </div>
              </div>
            ) : (
              <div className="text-sm text-slate-500">
                This file isn't tracked in Groovarr's library database (it was added outside Groovarr or not adopted yet).
              </div>
            )}
          </section>
        </div>
      )}
    </Drawer>
  );
}

// ---------------------------------------------------------------- delete

function DeleteDialog({ entry, onClose, onDeleted }: { entry: FileEntry; onClose: () => void; onDeleted: (path: string) => void }) {
  const toast = useToast();
  const preview = useQuery({
    queryKey: ["delete-preview", entry.path],
    queryFn: () => api.deletePreview(entry.path),
    gcTime: 0,
    staleTime: 0,
  });
  const del = useMutation({
    mutationFn: () => api.deleteFile(entry.path),
    onSuccess: (r) => {
      const parts = [`Deleted ${plural(r.deleted_files, "file")} (${bytes(r.freed_bytes)})`];
      if (r.library_removed) parts.push(`removed ${plural(r.library_removed, "track")} from the library`);
      if (r.playlists_updated) parts.push(`updated ${plural(r.playlists_updated, "playlist")}`);
      if (r.ok) toast.success(parts.join("; "));
      else toast.error(`${parts.join("; ")}. Some files could not be deleted: ${r.errors[0] ?? "unknown error"}`);
      onDeleted(r.path);
      onClose();
    },
    onError: (e) => toast.error(e),
  });
  const p = preview.data;
  const isDir = entry.type === "dir";
  return (
    <Modal
      open
      onClose={() => !del.isPending && onClose()}
      title={
        <span className="flex items-center gap-2 text-red-300">
          <Trash2 className="h-4 w-4" /> Delete {isDir ? "folder" : "file"}?
        </span>
      }
    >
      <div className="space-y-3 text-sm">
        <div className="rounded-md bg-base-950 px-3 py-2 font-mono text-xs text-slate-200 break-all">/music/{entry.path}</div>
        {preview.isLoading ? (
          <Spinner />
        ) : preview.error || !p ? (
          <ErrorBox error={preview.error ?? "No data"} />
        ) : (
          <ul className="space-y-1 text-slate-300">
            <li>
              {isDir ? (
                <>
                  <span className="font-semibold text-slate-100">{plural(p.files, "file")}</span> (
                  {bytes(p.bytes)}) will be permanently deleted from disk.
                </>
              ) : (
                <>This file ({bytes(p.bytes)}) will be permanently deleted from disk.</>
              )}
            </li>
            {p.library_tracks > 0 ? (
              <li>
                <span className="font-semibold text-slate-100">{plural(p.library_tracks, "track")}</span> will be removed from
                Groovarr's library, so {p.library_tracks === 1 ? "it" : "they"} won't show up as missing. You can download{" "}
                {p.library_tracks === 1 ? "it" : "them"} again later.
              </li>
            ) : (
              <li className="text-slate-500">No library tracks are affected.</li>
            )}
            {p.linked_copies > 0 && (
              <li className="text-slate-400">
                Also contains hardlinked copies of {plural(p.linked_copies, "track")} stored elsewhere; those originals are kept.
              </li>
            )}
            <li className="text-slate-500">Playlist (.m3u8) entries pointing at these files are removed and Navidrome rescans.</li>
          </ul>
        )}
        <div className="flex items-center gap-2 rounded-md border border-red-800/70 bg-red-950/30 px-3 py-2 text-red-200">
          <AlertTriangle className="h-4 w-4 shrink-0" /> This cannot be undone.
        </div>
        <div className="flex justify-end gap-2 pt-1">
          <button className="btn-secondary" onClick={onClose} disabled={del.isPending}>
            Cancel
          </button>
          <button className="btn-danger" onClick={() => del.mutate()} disabled={del.isPending || !p} autoFocus={false}>
            {del.isPending ? <Spinner size={16} /> : <Trash2 className="h-4 w-4" />} Delete permanently
          </button>
        </div>
      </div>
    </Modal>
  );
}

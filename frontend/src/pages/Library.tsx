import { Button, Table } from "@heroui/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUpCircle, ListMusic, RotateCcw, Trash2 } from "lucide-react";
import { useState } from "react";
import { api, type LibraryTrack } from "../api";
import { useToast } from "../components/toast";
import { GlassCard } from "../components/glass";
import { Badge, ConfirmButton, EmptyState, ErrorBox, PageHeader, PageLoader, Pager, SearchInput, SectionTitle, SelectField } from "../components/ui";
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
            <SearchInput
              label="Search library"
              className="w-full sm:w-72"
              placeholder="Search title, artist, album, path"
              value={search}
              onChange={(v) => {
                setSearch(v);
                reset();
              }}
            />
            <SelectField label="File status" className="w-40" value={status} onChange={(v) => { setStatus(v); reset(); }}
              options={[{ value: "", label: "All files" }, { value: "present", label: "Present" }, { value: "missing", label: "Missing" }]} />
            <SelectField label="Lyrics" className="w-52" value={lyrics} onChange={(v) => { setLyrics(v); reset(); }}
              options={[
                { value: "", label: "Any lyrics" },
                { value: "enhanced", label: "Word-synced lyrics" },
                { value: "synced", label: "Line-synced lyrics" },
                { value: "plain", label: "Plain lyrics" },
                { value: "missing", label: "No lyrics" },
                { value: "instrumental", label: "Instrumental" },
              ]} />
            <SelectField label="Source" className="w-48" value={lossy} onChange={(v) => { setLossy(v); reset(); }}
              options={[{ value: "", label: "Any source" }, { value: "0", label: "Lossless sources" }, { value: "1", label: "Lossy sources" }]} />
          </div>
          <GlassCard>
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
              <Table>
                <Table.ScrollContainer>
                  <Table.Content aria-label="Library tracks">
                    <Table.Header>
                      <Table.Column id="track" isRowHeader>Track</Table.Column>
                      <Table.Column id="path" className="hidden md:table-cell">Path</Table.Column>
                      <Table.Column id="file">File</Table.Column>
                      <Table.Column id="actions" className="text-right">Actions</Table.Column>
                    </Table.Header>
                    <Table.Body>
                      {q.data.tracks.map((t) => (
                        <LibraryRow key={t.id} t={t} />
                      ))}
                    </Table.Body>
                  </Table.Content>
                </Table.ScrollContainer>
              </Table>
            )}
          </GlassCard>
          {q.data && <Pager total={q.data.total} limit={limit} offset={offset} onChange={setOffset} />}
        </div>
        <GlassCard className="p-4 h-fit">
          <SectionTitle>
            <span className="flex items-center gap-1.5"><ListMusic className="h-3.5 w-3.5" /> Playlists (.m3u8)</span>
          </SectionTitle>
          {playlists.data?.playlists.length ? (
            <ul className="space-y-1.5 text-sm">
              {playlists.data.playlists.map((p) => (
                <li key={p.file} className="flex justify-between gap-2">
                  <span className="truncate text-foreground" title={`/music/${p.file}`}>
                    {p.name}
                  </span>
                  <span className="text-muted tabular-nums">{p.tracks}</span>
                </li>
              ))}
            </ul>
          ) : (
            <div className="text-sm text-muted">No playlists yet.</div>
          )}
        </GlassCard>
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
    <Table.Row id={t.id} className={t.status === "missing" ? "bg-danger/10" : ""}>
      <Table.Cell>
        <div className="font-medium">{t.title}</div>
        <div className="text-xs text-muted">
          {t.artist} · {t.album} · {formatDuration(t.duration_ms)}
        </div>
      </Table.Cell>
      <Table.Cell className="hidden md:table-cell">
        <div className="text-xs font-mono text-muted break-all max-w-md">
          {t.path}
          {t.extra_paths.map((p) => (
            <div key={p} className="opacity-70">
              ↳ {p}
            </div>
          ))}
        </div>
      </Table.Cell>
      <Table.Cell>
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
      </Table.Cell>
      <Table.Cell>
        <div className="flex justify-end gap-1">
          {t.status === "missing" ? (
            <Button variant="secondary" size="sm" onPress={() => requeue.mutate()} isDisabled={requeue.isPending} aria-label="Download it again">
              <RotateCcw className="h-3.5 w-3.5" /> Re-queue
            </Button>
          ) : (
            <ConfirmButton confirmLabel="Upgrade?" onConfirm={() => upgrade.mutate()} title="Re-download / upgrade">
              <ArrowUpCircle className="h-3.5 w-3.5" />
            </ConfirmButton>
          )}
          <ConfirmButton confirmLabel="Forget?" onConfirm={() => forget.mutate()} title="Forget (database only)">
            <Trash2 className="h-3.5 w-3.5" />
          </ConfirmButton>
        </div>
      </Table.Cell>
    </Table.Row>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MicVocal } from "lucide-react";
import { useRef } from "react";
import { api, type LyricsUpgrade } from "../api";
import { Alert } from "../dh/alert";
import { Dialog } from "../dh/dialog";
import { ProgressBar, Spinner } from "./ui";
import { useToast } from "./toast";

function useLyricsUpgrade() {
  const qc = useQueryClient();
  const toast = useToast();
  const query = useQuery({
    queryKey: ["lyrics-upgrade"],
    queryFn: api.lyricsUpgrade,
    // progress is not pushed over SSE, so poll while a scan is running
    refetchInterval: (q) => (q.state.data?.state === "running" ? 3000 : false),
  });
  const set = (data: LyricsUpgrade) => qc.setQueryData(["lyrics-upgrade"], data);
  const start = useMutation({
    mutationFn: api.startLyricsUpgrade,
    onSuccess: set,
    onError: (e) => toast.error(e),
  });
  const dismiss = useMutation({
    mutationFn: api.dismissLyricsUpgrade,
    onSuccess: set,
    onError: (e) => toast.error(e),
  });
  return { data: query.data, start, dismiss };
}

function Progress({ u }: { u: LyricsUpgrade }) {
  const pct = u.total ? Math.min(100, (u.scanned / u.total) * 100) : 0;
  return (
    <div className="space-y-1">
      <ProgressBar value={pct} className="max-w-md" />
      <div className="help">
        {u.scanned} / {u.total} tracks · {u.upgraded} upgraded to word-synced · {u.improved} other lyrics improved
      </div>
    </div>
  );
}

/**
 * Shown for the whole app: asks once whether to scan an existing library (when Groovarr 1.1 is first
 * started on one), and shows progress while the scan runs.
 */
export function LyricsUpgradeGate() {
  const { data, start, dismiss } = useLyricsUpgrade();
  // The dialog calls onConfirm and then onClose; only a plain close/"Not now" should dismiss.
  const confirmed = useRef(false);
  if (!data) return null;

  const prompt = data.state === "pending" && !data.blocked && data.eligible > 0;
  return (
    <>
      <Dialog
        open={prompt && !start.isPending}
        onClose={() => {
          if (confirmed.current) {
            confirmed.current = false;
            return;
          }
          dismiss.mutate();
        }}
        title="Upgrade your library to word-synced lyrics"
        text={
          data.resumable
            ? `A previous scan was interrupted after ${data.scanned} tracks. Resume it?`
            : `Groovarr 1.1 can save word-by-word lyrics (Enhanced LRC, .elrc) that Navidrome shows karaoke-style.`
        }
        confirm={data.resumable ? "Resume scan" : "Scan my library"}
        cancel="Not now"
        onConfirm={() => {
          confirmed.current = true;
          start.mutate();
        }}
      >
        <div className="space-y-3 text-sm text-slate-300">
          <p>
            Scan <strong>{data.eligible}</strong> track{data.eligible === 1 ? "" : "s"} and upgrade every song that has
            word timings on lrclib (or lrc.red as a fallback). Existing <code>.lrc</code> files are replaced by
            <code> .elrc</code> only where word-synced lyrics are found; nothing else is touched.
          </p>
          <p className="text-slate-400">
            It runs in the background and is throttled to be polite to the lyric services, so a large library can take
            a while. You can also run it later from Settings → Library.
          </p>
        </div>
      </Dialog>
      {data.state === "running" && (
        <div className="px-4 pt-3">
          <Alert kind="info" title="Scanning your library for word-synced lyrics…">
            {data.total ? `${data.scanned} of ${data.total} tracks checked, ${data.upgraded} upgraded so far.` : ""}
          </Alert>
        </div>
      )}
    </>
  );
}

/** Settings → Library: run (or re-run) the scan at any time. */
export function LyricsUpgradePanel() {
  const { data, start } = useLyricsUpgrade();
  if (!data) return null;
  const running = data.state === "running";
  return (
    <div className="rounded-md border border-base-700 p-3 space-y-2">
      <div className="flex items-center gap-2 font-medium text-slate-200">
        <MicVocal className="h-4 w-4 text-amber-300" /> Word-synced lyrics for your existing library
      </div>
      <div className="help">
        {data.enhanced} track{data.enhanced === 1 ? "" : "s"} already have word-synced lyrics; {data.eligible} could
        still be checked.
        {data.state === "done" && data.finished_at && ` Last scan: ${data.upgraded} upgraded.`}
      </div>
      {running && <Progress u={data} />}
      {data.blocked && <div className="help !text-amber-400">{data.blocked}</div>}
      <button
        type="button"
        className="btn-secondary"
        disabled={running || start.isPending || data.blocked !== null || data.eligible === 0}
        onClick={() => start.mutate()}
      >
        {running || start.isPending ? <Spinner size={14} /> : <MicVocal className="h-4 w-4" />}{" "}
        {data.resumable ? "Resume scan" : "Scan library for word-synced lyrics"}
      </button>
    </div>
  );
}

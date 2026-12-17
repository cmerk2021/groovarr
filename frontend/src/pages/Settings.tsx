import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, KeyRound, LogOut, Save, Undo2, Wand2, Zap } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, type SettingsPayload } from "../api";
import {
  BoolToggle,
  ConnectionsForm,
  FormatSelect,
  LyricsSelect,
  NumberInput,
  PatternPreview,
  SharingNote,
  TextInput,
  useDraft,
  type DraftApi,
} from "../components/SettingsForms";
import { LyricsUpgradePanel } from "../components/LyricsUpgrade";
import { useToast } from "../components/toast";
import { ErrorBox, Field, PageHeader, PageLoader, Spinner, Tabs, Toggle } from "../components/ui";

type Tab = "connections" | "library" | "matching" | "limits" | "general";
const TABS: { key: Tab; label: string }[] = [
  { key: "connections", label: "Connections" },
  { key: "library", label: "Library" },
  { key: "matching", label: "Matching" },
  { key: "limits", label: "Limits & resilience" },
  { key: "general", label: "General" },
];

export function SettingsPage() {
  const [params, setParams] = useSearchParams();
  const tab = (TABS.find((t) => t.key === params.get("tab"))?.key ?? "connections") as Tab;
  const q = useQuery({ queryKey: ["settings"], queryFn: api.settings });
  const draft = useDraft(q.data);
  const qc = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    mutationFn: () => api.saveSettings(draft.changes()),
    onSuccess: (data) => {
      qc.setQueryData(["settings"], data);
      draft.reset();
      toast.success("Settings saved");
      qc.invalidateQueries({ queryKey: ["status"] });
    },
    onError: (e) => toast.error(e),
  });
  if (q.isLoading) return <PageLoader />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  const payload = q.data;
  return (
    <div className="pb-20">
      <PageHeader
        title="Settings"
        actions={
          <Link to="/setup" className="btn-secondary">
            <Wand2 className="h-4 w-4" /> Re-run setup wizard
          </Link>
        }
      />
      <Tabs tabs={TABS} value={tab} onChange={(t) => setParams({ tab: t }, { replace: true })} />
      {tab === "connections" && (
        <div className="space-y-4">
          {payload.mock && <MockControls />}
          <ConnectionsForm payload={payload} draft={draft} />
        </div>
      )}
      {tab === "library" && <LibraryTab payload={payload} draft={draft} />}
      {tab === "matching" && <MatchingTab draft={draft} />}
      {tab === "limits" && <LimitsTab draft={draft} payload={payload} />}
      {tab === "general" && <GeneralTab draft={draft} payload={payload} />}

      {draft.dirty && (
        <div className="fixed bottom-0 left-0 right-0 lg:left-56 z-30 border-t border-base-700 bg-base-900/95 backdrop-blur px-4 py-3 flex items-center justify-end gap-2">
          <span className="text-sm text-slate-400 mr-auto">You have unsaved changes.</span>
          <button className="btn-ghost" onClick={draft.reset}>
            <Undo2 className="h-4 w-4" /> Discard
          </button>
          <button className="btn-primary" onClick={() => save.mutate()} disabled={save.isPending}>
            {save.isPending ? <Spinner /> : <Save className="h-4 w-4" />} Save
          </button>
        </div>
      )}
    </div>
  );
}

function Section({ title, children, description }: { title: string; children: ReactNode; description?: ReactNode }) {
  return (
    <div className="card p-5">
      <h2 className="font-semibold text-slate-100">{title}</h2>
      {description && <p className="text-xs text-slate-500 mt-0.5">{description}</p>}
      <div className="grid gap-4 md:grid-cols-2 mt-4">{children}</div>
    </div>
  );
}

function Full({ children }: { children: ReactNode }) {
  return <div className="md:col-span-2">{children}</div>;
}

function LibraryTab({ payload, draft }: { payload: SettingsPayload; draft: DraftApi }) {
  const fmt = draft.value("library_format");
  return (
    <div className="space-y-4">
      <Section title="Format" description="Every download is brought to this format. Output bitrate is never higher than the source's.">
        <Field label="Library format">
          <FormatSelect payload={payload} draft={draft} />
        </Field>
        <Field label="Parallel transcode jobs" help="Runs at low CPU priority (nice).">
          <NumberInput draft={draft} k="transcode_jobs" min={1} max={16} />
        </Field>
        {fmt === "custom" && (
          <>
            <Full>
              <div className="flex gap-2 rounded-md border border-amber-700/60 bg-amber-950/30 p-3 text-sm text-amber-200">
                <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-amber-400" />
                Advanced: these arguments are passed to ffmpeg between the input and output file. Wrong arguments make
                every track fail processing. Groovarr still wipes metadata and tags the result itself.
              </div>
            </Full>
            <Field label="Custom ffmpeg arguments" help='e.g. -c:a libopus -b:a 128k'>
              <TextInput draft={draft} k="custom_ffmpeg_args" />
            </Field>
            <Field label="Output extension" help="e.g. opus, ogg, mka">
              <TextInput draft={draft} k="custom_extension" />
            </Field>
          </>
        )}
        <Full>
          <BoolToggle
            draft={draft}
            k="skip_if_matching"
            label="Skip transcoding when the source already matches the target"
            description="e.g. an MP3 320 source with an MP3 320 target is copied untouched."
          />
        </Full>
      </Section>
      <Section title="Organization">
        <Full>
          <Field label="Folder pattern" help={`Tokens: ${payload.tokens.map((t) => `{${t}}`).join(" ")}`}>
            <TextInput draft={draft} k="folder_pattern" />
          </Field>
          <PatternPreview pattern={String(draft.value("folder_pattern") ?? "")} />
        </Full>
        <Full>
          <Field label="Playlist-folder file pattern" help="Used inside /music/<Playlist folder>/ for playlist-folder requests.">
            <TextInput draft={draft} k="playlist_pattern" />
          </Field>
          <PatternPreview pattern={String(draft.value("playlist_pattern") ?? "")} />
        </Full>
        <Full>
          <BoolToggle
            draft={draft}
            k="retag_existing"
            label="Re-tag tracks found already in the library"
            description="When an existing file is adopted, rewrite its tags from Spotify (the audio is not touched)."
          />
        </Full>
      </Section>
      <Section title="Tags, lyrics and loudness">
        <Field label="Lyrics (lrclib, lrc.red)">
          <LyricsSelect draft={draft} />
        </Field>
        <BoolToggle
          draft={draft}
          k="lyrics_word_sync"
          label="Word-synced lyrics (.elrc)"
          description="Save Enhanced LRC as .elrc when word timings exist. Navidrome reads it; the plain .lrc is replaced."
        />
        <Full>
          <LyricsUpgradePanel />
        </Full>
        <BoolToggle draft={draft} k="replaygain_enabled" label="Apply ReplayGain (rsgain)" />
        <Field label="ReplayGain target (LUFS)">
          <NumberInput draft={draft} k="replaygain_target" step={1} min={-30} max={-5} />
        </Field>
      </Section>
      <Section title="Originals">
        <Full>
          <BoolToggle
            draft={draft}
            k="delete_originals"
            label="Delete the original from /downloads after successful processing"
          />
        </Full>
        <Full>
          <BoolToggle
            draft={draft}
            k="archive_originals"
            label="Archive lossless originals to /music-originals"
            description={
              payload.paths.originals_mounted
                ? `${payload.paths.originals} is mounted.`
                : `${payload.paths.originals} is not mounted — archiving is skipped until you add that volume.`
            }
          />
        </Full>
      </Section>
    </div>
  );
}

function MatchingTab({ draft }: { draft: DraftApi }) {
  return (
    <div className="space-y-4">
      <Section
        title="Scoring thresholds"
        description="Candidates are scored 0–100. At or above the auto threshold they download automatically; between floor and auto they wait in Approvals; below the floor the track is Unavailable."
      >
        <Field label="Auto-download threshold">
          <NumberInput draft={draft} k="auto_threshold" min={1} max={100} />
        </Field>
        <Field label="Approval floor">
          <NumberInput draft={draft} k="floor_threshold" min={0} max={100} />
        </Field>
        <Field label="Duration tolerance (seconds)" help="Allowed difference from Spotify's duration.">
          <NumberInput draft={draft} k="duration_tolerance" min={1} max={60} />
        </Field>
        <Field label="Max download attempts" help="Per track, before it is marked Failed.">
          <NumberInput draft={draft} k="max_attempts" min={1} max={10} />
        </Field>
      </Section>
      <Section title="Quality" description="Lossless (FLAC/ALAC/WAV) is always preferred.">
        <Field label="Minimum lossy bitrate (kbps)" help="Lossy files below this are never used.">
          <NumberInput draft={draft} k="min_lossy_bitrate" min={64} max={320} />
        </Field>
        <div />
        <BoolToggle
          draft={draft}
          k="spectral_check"
          label="Spectral check for fake lossless"
          description="Rejects 'lossless' files whose spectrum shows a lossy encoder's cutoff."
        />
        <Field label="Spectral cutoff (kHz)" help="A sharp cutoff below this marks the file as fake.">
          <NumberInput draft={draft} k="spectral_cutoff_khz" step={0.5} min={12} max={22} />
        </Field>
      </Section>
    </div>
  );
}

function LimitsTab({ draft, payload }: { draft: DraftApi; payload: SettingsPayload }) {
  const qc = useQueryClient();
  const toast = useToast();
  const preset = useMutation({
    mutationFn: (name: string) => api.applyPreset(name),
    onSuccess: (data, name) => {
      qc.setQueryData(["settings"], data);
      toast.success(`Applied the ${name} preset`);
    },
    onError: (e) => toast.error(e),
  });
  return (
    <div className="space-y-4">
      <Section
        title="Soulseek search and download limits"
        description="Being gentle with the network keeps your account in good standing."
      >
        <Full>
          <div className="flex flex-wrap gap-2">
            {Object.keys(payload.presets).map((p) => (
              <button key={p} className="btn-secondary capitalize" onClick={() => preset.mutate(p)} disabled={preset.isPending}>
                <Zap className="h-4 w-4" /> {p}
              </button>
            ))}
          </div>
        </Full>
        <Field label="Concurrent searches">
          <NumberInput draft={draft} k="max_concurrent_searches" min={1} max={10} />
        </Field>
        <Field label="Minimum gap between searches (s)">
          <NumberInput draft={draft} k="search_min_gap" step={0.5} min={0} max={60} />
        </Field>
        <Field label="Searches per hour">
          <NumberInput draft={draft} k="searches_per_hour" min={1} max={5000} />
        </Field>
        <Field label="Burst allowance">
          <NumberInput draft={draft} k="search_burst" min={1} max={100} />
        </Field>
        <Field label="Concurrent downloads">
          <NumberInput draft={draft} k="max_concurrent_downloads" min={1} max={50} />
        </Field>
        <Field label="Search timeout (s)">
          <NumberInput draft={draft} k="slskd_search_timeout" min={5} max={120} />
        </Field>
        <Field label="Search result cache (s)">
          <NumberInput draft={draft} k="search_cache_ttl" min={0} max={86400} />
        </Field>
        <Field label="Give up on a remotely queued download after (min)">
          <NumberInput draft={draft} k="download_stall_minutes" min={2} max={1440} />
        </Field>
      </Section>
      <Section title="Disk guard and scans">
        <Field label="Minimum free space (GB)" help="New downloads pause below this on /music or /downloads.">
          <NumberInput draft={draft} k="min_free_gb" step={0.5} min={0} />
        </Field>
        <div />
        <Field label="Scan debounce (s)" help="Navidrome scan after this long without new completions.">
          <NumberInput draft={draft} k="scan_debounce" min={5} max={3600} />
        </Field>
        <Field label="Scan max wait (s)" help="…but never later than this after the first completion.">
          <NumberInput draft={draft} k="scan_max_wait" min={30} max={86400} />
        </Field>
      </Section>
    </div>
  );
}

function GeneralTab({ draft, payload }: { draft: DraftApi; payload: SettingsPayload }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [cur, setCur] = useState("");
  const [next, setNext] = useState("");
  const change = useMutation({
    mutationFn: () => api.changePassword(cur, next),
    onSuccess: () => {
      toast.success("Password changed");
      setCur("");
      setNext("");
    },
    onError: (e) => toast.error(e),
  });
  const logout = useMutation({
    mutationFn: api.logout,
    onSettled: () => {
      qc.clear();
      qc.invalidateQueries({ queryKey: ["auth"] });
    },
  });
  return (
    <div className="space-y-4">
      <Section title="Logging">
        <Field label="Log level">
          <select className="input" value={String(draft.value("log_level"))} onChange={(e) => draft.set("log_level", e.target.value)}>
            {["DEBUG", "INFO", "WARNING", "ERROR"].map((l) => (
              <option key={l}>{l}</option>
            ))}
          </select>
        </Field>
      </Section>
      <Section title="Account">
        <Field label="Current password">
          <input className="input" type="password" value={cur} onChange={(e) => setCur(e.target.value)} autoComplete="current-password" />
        </Field>
        <Field label="New password" help="At least 8 characters.">
          <input className="input" type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" />
        </Field>
        <Full>
          <div className="flex gap-2">
            <button className="btn-secondary" onClick={() => change.mutate()} disabled={!cur || next.length < 8 || change.isPending}>
              <KeyRound className="h-4 w-4" /> Change password
            </button>
            <button className="btn-ghost" onClick={() => logout.mutate()}>
              <LogOut className="h-4 w-4" /> Log out
            </button>
          </div>
        </Full>
      </Section>
      <div className="card p-5 space-y-3">
        <h2 className="font-semibold text-slate-100">Sharing on Soulseek</h2>
        <SharingNote text={payload.sharing_note} />
        <div className="text-xs text-slate-500">
          Paths inside the container: music {payload.paths.music}, downloads {payload.paths.downloads}, originals{" "}
          {payload.paths.originals}
          {payload.paths.originals_mounted ? "" : " (not mounted)"}.
        </div>
      </div>
    </div>
  );
}

function MockControls() {
  const toast = useToast();
  const qc = useQueryClient();
  const status = useQuery({ queryKey: ["status"], queryFn: api.status });
  const up = status.data?.health.services.slskd.status === "up";
  const toggle = useMutation({
    mutationFn: (v: boolean) => api.mockSlskd(v),
    onSuccess: (r) => {
      toast.info(r.up ? "Mock slskd started" : "Mock slskd stopped — work pauses until it's back");
      setTimeout(() => qc.invalidateQueries({ queryKey: ["status"] }), 1500);
    },
    onError: (e) => toast.error(e),
  });
  return (
    <div className="card p-4 border-violet-700/50">
      <div className="font-semibold text-violet-200 mb-2">Demo mode</div>
      <Toggle
        checked={up}
        onChange={(v) => toggle.mutate(v)}
        label="Mock slskd running"
        description="Turn off to watch Groovarr pause dependent work without failing items, then back on to resume."
      />
    </div>
  );
}

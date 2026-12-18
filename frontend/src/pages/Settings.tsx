import { Input, Button } from "@heroui/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, KeyRound, LogOut, Save, Sparkles, Undo2, Wand2, Zap } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, type Settings, type SettingsPayload } from "../api";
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
import { GlassCard } from "../components/glass";
import { ConfirmButton, ErrorBox, Field, Notice, PageHeader, PageLoader, SelectField, Spinner, Tabs, Toggle } from "../components/ui";
import { openWelcome } from "../components/Welcome";
import { useAppearance } from "../lib/appearance";
import type { BackgroundStyle, ThemePref } from "../lib/appearance";

type Tab = "connections" | "library" | "downloads" | "lyrics" | "discover" | "appearance" | "system";
const TABS: { key: Tab; label: string }[] = [
  { key: "connections", label: "Connections" },
  { key: "library", label: "Library" },
  { key: "downloads", label: "Downloads" },
  { key: "lyrics", label: "Lyrics" },
  { key: "discover", label: "Discover" },
  { key: "appearance", label: "Appearance" },
  { key: "system", label: "System" },
];
// v1 bookmarks (?tab=matching|limits|general) keep working
const LEGACY_TABS: Record<string, Tab> = { matching: "downloads", limits: "downloads", general: "system" };

/** Settings each tab owns; "Reset to defaults" restores exactly these (never secrets or credentials). */
const TAB_KEYS: Record<Tab, (keyof Settings)[]> = {
  connections: [
    "navidrome_url", "navidrome_username", "slskd_url", "slskd_username", "slskd_download_path", "slskd_share_scan",
    "spotify_market",
  ],
  library: [
    "library_format", "custom_ffmpeg_args", "custom_extension", "skip_if_matching", "transcode_jobs", "folder_pattern",
    "playlist_pattern", "retag_existing", "replaygain_enabled", "replaygain_target", "archive_originals", "delete_originals",
  ],
  downloads: [
    "auto_threshold", "floor_threshold", "duration_tolerance", "max_attempts", "min_lossy_bitrate", "spectral_check",
    "spectral_cutoff_khz", "max_concurrent_searches", "search_min_gap", "searches_per_hour", "search_burst",
    "max_concurrent_downloads", "slskd_search_timeout", "search_cache_ttl", "download_stall_minutes", "min_free_gb",
    "scan_debounce", "scan_max_wait",
  ],
  lyrics: ["lyrics_mode", "lyrics_word_sync"],
  discover: ["discover_enabled", "discover_refresh_hours"],
  appearance: ["appearance_theme", "appearance_reduce_effects", "appearance_background"],
  system: ["log_level"],
};

export function SettingsPage() {
  const [params, setParams] = useSearchParams();
  const raw = params.get("tab") ?? "";
  const tab = (TABS.find((t) => t.key === raw)?.key ?? LEGACY_TABS[raw] ?? "connections") as Tab;
  const q = useQuery({ queryKey: ["settings"], queryFn: api.settings });
  const draft = useDraft(q.data);
  const qc = useQueryClient();
  const toast = useToast();
  const appearance = useAppearance();
  const [savedAt, setSavedAt] = useState<number | null>(null);
  const afterSave = (data: SettingsPayload, msg: string) => {
    qc.setQueryData(["settings"], data);
    draft.reset();
    setSavedAt(Date.now());
    toast.success(msg);
    qc.invalidateQueries({ queryKey: ["status"] });
    qc.invalidateQueries({ queryKey: ["dashboard"] });
    appearance.set({
      theme: data.settings.appearance_theme,
      reduce: data.settings.appearance_reduce_effects,
      background: data.settings.appearance_background,
    });
  };
  const save = useMutation({
    mutationFn: () => api.saveSettings(draft.changes()),
    onSuccess: (data) => afterSave(data, "Settings saved"),
    onError: (e) => toast.error(e),
  });
  const reset = useMutation({
    mutationFn: () => {
      const defaults = q.data!.defaults;
      const values: Record<string, unknown> = {};
      for (const k of TAB_KEYS[tab]) values[k] = defaults[k];
      return api.saveSettings(values);
    },
    onSuccess: (data) => afterSave(data, `${TABS.find((t) => t.key === tab)?.label} settings reset to defaults`),
    onError: (e) => toast.error(e),
  });
  if (q.isLoading) return <PageLoader />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  const payload = q.data;
  const changeTab = (t: Tab) => {
    setSavedAt(null);
    setParams({ tab: t }, { replace: true });
  };
  return (
    <div className="pb-20">
      <PageHeader
        title="Settings"
        actions={
          <>
            <Link to="/setup">
              <Button variant="secondary">
                <Wand2 className="h-4 w-4" /> Re-run setup wizard
              </Button>
            </Link>
            <Button variant="secondary" onPress={() => openWelcome("wizard")}>
              <Sparkles className="h-4 w-4" /> v2 wizard
            </Button>
          </>
        }
      />
      <Tabs tabs={TABS} value={tab} onChange={changeTab} label="Settings sections" />
      {tab === "connections" && (
        <div className="space-y-4">
          {payload.mock && <MockControls />}
          <ConnectionsForm payload={payload} draft={draft} />
        </div>
      )}
      {tab === "library" && <LibraryTab payload={payload} draft={draft} />}
      {tab === "downloads" && (
        <div className="space-y-4">
          <MatchingTab draft={draft} />
          <LimitsTab draft={draft} payload={payload} />
        </div>
      )}
      {tab === "lyrics" && <LyricsTab draft={draft} />}
      {tab === "discover" && <DiscoverTab draft={draft} />}
      {tab === "appearance" && <AppearanceTab draft={draft} />}
      {tab === "system" && <SystemTab draft={draft} payload={payload} />}

      <div className="flex items-center gap-3 mt-6">
        <ConfirmButton confirmLabel="Reset this tab?" disabled={reset.isPending} onConfirm={() => reset.mutate()}>
          <Undo2 className="h-3.5 w-3.5" /> Reset to defaults
        </ConfirmButton>
        {tab === "connections" && <span className="text-xs text-muted">Credentials are never reset.</span>}
        {savedAt && !draft.dirty && (
          <span className="flex items-center gap-1.5 text-sm text-success fade-in" role="status">
            <Check className="h-4 w-4" /> Saved
          </span>
        )}
      </div>

      {draft.dirty && (
        <div className="!fixed bottom-3 left-3 right-3 lg:left-[16.5rem] z-30 glass glass-strong rounded-2xl px-4 py-3 flex items-center justify-end gap-2 pop-in">
          <span className="text-sm text-muted mr-auto">You have unsaved changes.</span>
          <Button variant="ghost" onPress={draft.reset}>
            <Undo2 className="h-4 w-4" /> Discard
          </Button>
          <Button onPress={() => save.mutate()} isDisabled={save.isPending}>
            {save.isPending ? <Spinner /> : <Save className="h-4 w-4" />} Save
          </Button>
        </div>
      )}
    </div>
  );
}

function Section({ title, children, description }: { title: string; children: ReactNode; description?: ReactNode }) {
  return (
    <GlassCard className="p-5">
      <h2 className="font-semibold">{title}</h2>
      {description && <p className="text-xs text-muted mt-0.5">{description}</p>}
      <div className="grid gap-4 md:grid-cols-2 mt-4">{children}</div>
    </GlassCard>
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
              <Notice kind="warn" title="Advanced setting">
                These arguments are passed to ffmpeg between the input and output file. Wrong arguments make every track
                fail processing. Groovarr still wipes metadata and tags the result itself.
              </Notice>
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
      <Section title="Loudness">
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
              <Button variant="secondary" key={p} className="capitalize" onPress={() => preset.mutate(p)} isDisabled={preset.isPending}>
                <Zap className="h-4 w-4" /> {p}
              </Button>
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

function SystemTab({ draft, payload }: { draft: DraftApi; payload: SettingsPayload }) {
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
          <SelectField
            label="Log level"
            value={String(draft.value("log_level"))}
            onChange={(v) => draft.set("log_level", v)}
            options={["DEBUG", "INFO", "WARNING", "ERROR"].map((l) => ({ value: l, label: l }))}
          />
        </Field>
      </Section>
      <Section title="Account">
        <Field label="Current password">
          <Input type="password" value={cur} onChange={(e) => setCur(e.target.value)} autoComplete="current-password" />
        </Field>
        <Field label="New password" help="At least 8 characters.">
          <Input type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" />
        </Field>
        <Full>
          <div className="flex gap-2">
            <Button variant="secondary"  onPress={() => change.mutate()} isDisabled={!cur || next.length < 8 || change.isPending}>
              <KeyRound className="h-4 w-4" /> Change password
            </Button>
            <Button variant="ghost"  onPress={() => logout.mutate()}>
              <LogOut className="h-4 w-4" /> Log out
            </Button>
          </div>
        </Full>
      </Section>
      <GlassCard className="p-5 space-y-3">
        <h2 className="font-semibold">Sharing on Soulseek</h2>
        <SharingNote text={payload.sharing_note} />
        <div className="text-xs text-muted">
          Paths inside the container: music {payload.paths.music}, downloads {payload.paths.downloads}, originals{" "}
          {payload.paths.originals}
          {payload.paths.originals_mounted ? "" : " (not mounted)"}.
        </div>
      </GlassCard>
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
    <GlassCard className="p-4">
      <div className="font-semibold mb-2">Demo mode</div>
      <Toggle
        checked={up}
        onChange={(v) => toggle.mutate(v)}
        label="Mock slskd running"
        description="Turn off to watch Groovarr pause dependent work without failing items, then back on to resume."
      />
    </GlassCard>
  );
}

function LyricsTab({ draft }: { draft: DraftApi }) {
  return (
    <div className="space-y-4">
      <Section title="Lyrics" description="Word-synced preferred, then line-synced, then plain. lrclib is the main source, lrc.red the fallback.">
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
      </Section>
    </div>
  );
}

function DiscoverTab({ draft }: { draft: DraftApi }) {
  const toast = useToast();
  const qc = useQueryClient();
  const reset = useMutation({
    mutationFn: api.resetDismissals,
    onSuccess: () => {
      toast.success("Dismissals cleared. Those suggestions may appear again.");
      qc.invalidateQueries({ queryKey: ["discover"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (e) => toast.error(e),
  });
  return (
    <div className="space-y-4">
      <Section
        title="Discover"
        description="Suggests artists and albums similar to your library using ListenBrainz and MusicBrainz (no account or API key). Results are matched on Spotify, which stays the source for tags and downloads."
      >
        <Full>
          <BoolToggle
            draft={draft}
            k="discover_enabled"
            label="Enable Discover"
            description="Off by default. When on, a slow daily task builds the suggestions; nothing is fetched while you browse."
          />
        </Full>
        <Field label="Refresh interval (hours)" help="How often the “Discover refresh” task runs (6 to 168). You can also run it from Tasks.">
          <NumberInput draft={draft} k="discover_refresh_hours" min={6} max={168} />
        </Field>
        <Field label="Dismissed suggestions" help="“Not interested” choices are remembered until you reset them.">
          <div>
            <ConfirmButton confirmLabel="Reset dismissals?" disabled={reset.isPending} onConfirm={() => reset.mutate()}>
              Reset dismissals
            </ConfirmButton>
          </div>
        </Field>
      </Section>
    </div>
  );
}

function AppearanceTab({ draft }: { draft: DraftApi }) {
  const appearance = useAppearance();
  return (
    <div className="space-y-4">
      <Section title="Look" description="Changes apply immediately; save to keep them on your other devices.">
        <Field label="Theme">
          <SelectField
            label="Theme"
            value={String(draft.value("appearance_theme"))}
            onChange={(v) => {
              draft.set("appearance_theme", v);
              appearance.set({ theme: v as ThemePref });
            }}
            options={[
              { value: "dark", label: "Dark" },
              { value: "light", label: "Light" },
              { value: "system", label: "Match system" },
            ]}
          />
        </Field>
        <Field label="Background" help="Adaptive tints the page from the cover art on album, artist and track pages.">
          <SelectField
            label="Background"
            value={String(draft.value("appearance_background"))}
            onChange={(v) => {
              draft.set("appearance_background", v);
              appearance.set({ background: v as BackgroundStyle });
            }}
            options={[
              { value: "adaptive", label: "Adaptive (cover art / page colour)" },
              { value: "gradient", label: "Page colour gradient" },
              { value: "solid", label: "Solid" },
            ]}
          />
        </Field>
        <Full>
          <Toggle
            checked={Boolean(draft.value("appearance_reduce_effects"))}
            onChange={(v) => {
              draft.set("appearance_reduce_effects", v);
              appearance.set({ reduce: v });
            }}
            label="Reduce effects"
            description="No blur, no animation, solid surfaces. Easier on slow devices and for motion sensitivity."
          />
        </Full>
        {appearance.lowPower && (
          <Full>
            <Notice kind="info">Effects are off automatically because {appearance.lowPower}.</Notice>
          </Full>
        )}
      </Section>
    </div>
  );
}

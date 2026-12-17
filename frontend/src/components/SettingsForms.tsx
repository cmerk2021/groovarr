import { useMutation, useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Info, PlugZap, XCircle } from "lucide-react";
import { useState, type ReactNode } from "react";
import {
  api,
  SECRET_FIELDS,
  type SecretField,
  type ServiceName,
  type Settings,
  type SettingsPayload,
  type TestResult,
} from "../api";
import { useDebounced } from "../lib/hooks";
import { Field, Spinner, Toggle } from "./ui";

export type Draft = Partial<Record<keyof Settings, unknown>>;

/** Edits layered over saved settings. Secret fields only appear in edits once typed. */
export function useDraft(payload: SettingsPayload | undefined) {
  const [edits, setEdits] = useState<Draft>({});
  const saved = payload?.settings;
  const value = <K extends keyof Settings>(key: K): Settings[K] =>
    (key in edits ? (edits[key] as Settings[K]) : (saved?.[key] as Settings[K]));
  const set = (key: keyof Settings, v: unknown) => setEdits((e) => ({ ...e, [key]: v }));
  const changes = (): Draft => {
    const out: Draft = {};
    for (const [k, v] of Object.entries(edits)) {
      const key = k as keyof Settings;
      if ((SECRET_FIELDS as readonly string[]).includes(k)) {
        if (typeof v === "string" && v !== "") out[key] = v;
      } else if (!saved || saved[key] !== v) {
        out[key] = v;
      }
    }
    return out;
  };
  const dirty = Object.keys(changes()).length > 0;
  const reset = () => setEdits({});
  return { value, set, changes, dirty, reset, edits };
}

export type DraftApi = ReturnType<typeof useDraft>;

export function TextInput({
  draft,
  k,
  placeholder,
  type = "text",
}: {
  draft: DraftApi;
  k: keyof Settings;
  placeholder?: string;
  type?: string;
}) {
  return (
    <input
      className="input"
      type={type}
      placeholder={placeholder}
      value={String(draft.value(k) ?? "")}
      onChange={(e) => draft.set(k, e.target.value)}
      autoComplete="off"
      spellCheck={false}
    />
  );
}

export function NumberInput({
  draft,
  k,
  step = 1,
  min,
  max,
}: {
  draft: DraftApi;
  k: keyof Settings;
  step?: number;
  min?: number;
  max?: number;
}) {
  const v = draft.value(k);
  return (
    <input
      className="input"
      type="number"
      step={step}
      min={min}
      max={max}
      value={v === undefined || v === null ? "" : String(v)}
      onChange={(e) => draft.set(k, e.target.value === "" ? "" : Number(e.target.value))}
    />
  );
}

export function SecretInput({ draft, k, payload }: { draft: DraftApi; k: SecretField; payload: SettingsPayload }) {
  const isSet = payload.settings[`${k}_set` as keyof Settings] as boolean;
  return (
    <input
      className="input"
      type="password"
      autoComplete="new-password"
      placeholder={isSet ? "•••••••• saved (type to replace)" : ""}
      value={typeof draft.edits[k] === "string" ? (draft.edits[k] as string) : ""}
      onChange={(e) => draft.set(k, e.target.value)}
    />
  );
}

export function BoolToggle({
  draft,
  k,
  label,
  description,
}: {
  draft: DraftApi;
  k: keyof Settings;
  label: ReactNode;
  description?: ReactNode;
}) {
  return <Toggle checked={Boolean(draft.value(k))} onChange={(v) => draft.set(k, v)} label={label} description={description} />;
}

const SERVICE_KEYS: Record<ServiceName, (keyof Settings)[]> = {
  slskd: ["slskd_url", "slskd_api_key", "slskd_username", "slskd_password", "slskd_download_path"],
  navidrome: ["navidrome_url", "navidrome_username", "navidrome_password"],
  spotify: ["spotify_client_id", "spotify_client_secret", "spotify_market"],
};

export function TestResultView({ result }: { result: TestResult }) {
  return (
    <div
      className={`mt-3 rounded-md border p-3 text-sm ${
        result.ok ? "border-emerald-700 bg-emerald-950/30" : "border-red-700 bg-red-950/30"
      }`}
    >
      <div className="flex items-start gap-2">
        {result.ok ? (
          <CheckCircle2 className="h-4 w-4 text-emerald-400 mt-0.5 shrink-0" />
        ) : (
          <XCircle className="h-4 w-4 text-red-400 mt-0.5 shrink-0" />
        )}
        <div className={result.ok ? "text-emerald-200" : "text-red-200"}>{result.message}</div>
      </div>
      {result.warning && (
        <div className="flex items-start gap-2 mt-2 text-amber-200">
          <AlertTriangle className="h-4 w-4 text-amber-400 mt-0.5 shrink-0" />
          <div>{result.warning}</div>
        </div>
      )}
    </div>
  );
}

function ServiceCard({
  service,
  title,
  draft,
  children,
  onResult,
}: {
  service: ServiceName;
  title: string;
  draft: DraftApi;
  children: ReactNode;
  onResult?: (service: ServiceName, ok: boolean) => void;
}) {
  const [result, setResult] = useState<TestResult | null>(null);
  const test = useMutation({
    mutationFn: () => {
      const overrides: Record<string, unknown> = {};
      const changes = draft.changes();
      for (const k of SERVICE_KEYS[service]) if (k in changes) overrides[k] = changes[k];
      return api.testService(service, overrides);
    },
    onSuccess: (r) => {
      setResult(r);
      onResult?.(service, r.ok);
    },
    onError: (e) => {
      setResult({ ok: false, message: e instanceof Error ? e.message : String(e) });
      onResult?.(service, false);
    },
  });
  return (
    <div className="card p-4">
      <div className="flex items-center justify-between mb-3">
        <h3 className="font-semibold text-slate-100">{title}</h3>
        <button type="button" className="btn-secondary btn-sm" onClick={() => test.mutate()} disabled={test.isPending}>
          {test.isPending ? <Spinner size={14} /> : <PlugZap className="h-3.5 w-3.5" />}
          Test
        </button>
      </div>
      <div className="grid gap-3 md:grid-cols-2">{children}</div>
      {result && <TestResultView result={result} />}
    </div>
  );
}

export function SharingNote({ text }: { text: string }) {
  return (
    <div className="flex gap-2 rounded-md border border-sky-800/60 bg-sky-950/30 p-3 text-sm text-sky-100">
      <Info className="h-4 w-4 text-sky-400 mt-0.5 shrink-0" />
      <div>{text}</div>
    </div>
  );
}

export function ConnectionsForm({
  payload,
  draft,
  onResult,
}: {
  payload: SettingsPayload;
  draft: DraftApi;
  onResult?: (service: ServiceName, ok: boolean) => void;
}) {
  return (
    <div className="space-y-4">
      <ServiceCard service="navidrome" title="Navidrome" draft={draft} onResult={onResult}>
        <div className="md:col-span-2">
          <Field label="Base URL" help="Where Navidrome is reachable from the Groovarr container, e.g. http://navidrome:4533">
            <TextInput draft={draft} k="navidrome_url" placeholder="http://navidrome:4533" />
          </Field>
        </div>
        <Field label="Username">
          <TextInput draft={draft} k="navidrome_username" />
        </Field>
        <Field label="Password" help="Used for Subsonic salted-token auth; stored encrypted.">
          <SecretInput draft={draft} k="navidrome_password" payload={payload} />
        </Field>
      </ServiceCard>

      <ServiceCard service="slskd" title="slskd (Soulseek)" draft={draft} onResult={onResult}>
        <div className="md:col-span-2">
          <Field label="Base URL" help="e.g. http://slskd:5030">
            <TextInput draft={draft} k="slskd_url" placeholder="http://slskd:5030" />
          </Field>
        </div>
        <div className="md:col-span-2">
          <Field label="API key" help="Recommended. Create one in slskd's config (web.authentication.api_keys).">
            <SecretInput draft={draft} k="slskd_api_key" payload={payload} />
          </Field>
        </div>
        <Field label="Username (fallback)" help="Only used when no API key is set.">
          <TextInput draft={draft} k="slskd_username" />
        </Field>
        <Field label="Password (fallback)">
          <SecretInput draft={draft} k="slskd_password" payload={payload} />
        </Field>
        <div className="md:col-span-2">
          <Field
            label="Path mapping (optional)"
            help={`slskd's own path to its downloads folder, only if it differs from Groovarr's ${payload.paths.downloads} (e.g. /app/downloads). Leave empty when both containers use the same path.`}
          >
            <TextInput draft={draft} k="slskd_download_path" placeholder="(same as Groovarr)" />
          </Field>
        </div>
        <div className="md:col-span-2">
          <BoolToggle
            draft={draft}
            k="slskd_share_scan"
            label="Trigger an slskd share rescan after new music is added"
            description="Useful if slskd shares your music folder."
          />
        </div>
        <div className="md:col-span-2">
          <SharingNote text={payload.sharing_note} />
        </div>
      </ServiceCard>

      <ServiceCard service="spotify" title="Spotify" draft={draft} onResult={onResult}>
        <Field label="Client ID" help="Create an app at developer.spotify.com/dashboard.">
          <TextInput draft={draft} k="spotify_client_id" />
        </Field>
        <Field label="Client secret">
          <SecretInput draft={draft} k="spotify_client_secret" payload={payload} />
        </Field>
        <Field label="Market" help="Two-letter country code used for availability, e.g. US, GB, DE.">
          <TextInput draft={draft} k="spotify_market" placeholder="US" />
        </Field>
        <div className="md:col-span-2 flex gap-2 rounded-md border border-base-600 bg-base-850 p-3 text-xs text-slate-400">
          <Info className="h-4 w-4 shrink-0 text-slate-500" />
          <span>
            Groovarr uses your own app credentials (client credentials flow, no Spotify login). Only public catalog
            data is available: private playlists, Liked Songs and Spotify's own editorial/algorithmic playlists are
            not supported.
          </span>
        </div>
      </ServiceCard>
    </div>
  );
}

export function PatternPreview({ pattern }: { pattern: string }) {
  const debounced = useDebounced(pattern, 400);
  const q = useQuery({
    queryKey: ["pattern-preview", debounced],
    queryFn: () => api.previewPattern(debounced),
    enabled: debounced.trim().length > 0,
    staleTime: Infinity,
  });
  if (!q.data) return null;
  if (!q.data.ok) return <div className="help !text-red-400">{q.data.error}</div>;
  return (
    <div className="help font-mono space-y-0.5">
      {q.data.examples?.map((e) => (
        <div key={e}>/music/{e}</div>
      ))}
    </div>
  );
}

export function FormatSelect({ payload, draft }: { payload: SettingsPayload; draft: DraftApi }) {
  return (
    <select className="input" value={String(draft.value("library_format"))} onChange={(e) => draft.set("library_format", e.target.value)}>
      {payload.formats.map((f) => (
        <option key={f.key} value={f.key}>
          {f.label}
        </option>
      ))}
    </select>
  );
}

export function LyricsSelect({ draft }: { draft: DraftApi }) {
  return (
    <select className="input" value={String(draft.value("lyrics_mode"))} onChange={(e) => draft.set("lyrics_mode", e.target.value)}>
      <option value="both">Embed in file and .lrc/.elrc sidecar</option>
      <option value="embed">Embed in file only</option>
      <option value="sidecar">.lrc/.elrc sidecar only</option>
      <option value="off">Off</option>
    </select>
  );
}

export function LibraryBasics({ payload, draft }: { payload: SettingsPayload; draft: DraftApi }) {
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <Field
        label="Library format"
        help="Every download is converted to this format. Never transcodes upward; lossy sources are flagged."
      >
        <FormatSelect payload={payload} draft={draft} />
      </Field>
      <Field label="Lyrics (lrclib, lrc.red)" help="Word-synced preferred, then line-synced, then plain. lrc.red is the fallback source.">
        <LyricsSelect draft={draft} />
      </Field>
      <div className="md:col-span-2">
        <Field
          label="Folder pattern"
          help={
            <>
              Tokens: {payload.tokens.map((t) => `{${t}}`).join(" ")} — "/" separates folders; empty segments
              (like {"{discfolder}"} on single-disc albums) are dropped.
            </>
          }
        >
          <TextInput draft={draft} k="folder_pattern" />
        </Field>
        <PatternPreview pattern={String(draft.value("folder_pattern") ?? "")} />
      </div>
      <div className="space-y-3">
        <BoolToggle draft={draft} k="replaygain_enabled" label="Apply ReplayGain (rsgain)" />
        <Field label="ReplayGain target (LUFS)" help="-14 suits streaming-style loudness; -18 is the classic RG2 reference.">
          <NumberInput draft={draft} k="replaygain_target" step={1} min={-30} max={-5} />
        </Field>
      </div>
    </div>
  );
}

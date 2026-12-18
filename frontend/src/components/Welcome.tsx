import { Button } from "@heroui/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, type AuthStatus, type Settings } from "../api";
import { useAppearance, type BackgroundStyle, type ThemePref } from "../lib/appearance";
import { useToast } from "./toast";
import { Modal, SelectField, Toggle } from "./ui";

export type WelcomeMode = "intro" | "wizard";
const EVENT = "groovarr:welcome";

/** Replay the intro (About) or re-run the wizard (Settings) from anywhere. */
export function openWelcome(mode: WelcomeMode) {
  window.dispatchEvent(new CustomEvent<WelcomeMode>(EVENT, { detail: mode }));
}

const INTRO_MS = 4200;

function Intro({ onDone, still }: { onDone: () => void; still: boolean }) {
  useEffect(() => {
    if (still) return;
    const t = setTimeout(onDone, INTRO_MS);
    return () => clearTimeout(t);
  }, [onDone, still]);
  return (
    <div className="fixed inset-0 z-[100] text-white" role="dialog" aria-label="Welcome to Groovarr v2">
      <div className="intro-bg">
        {!still && (
          <>
            <div className="intro-blob intro-blob--a" />
            <div className="intro-blob intro-blob--b" />
            <div className="intro-blob intro-blob--c" />
          </>
        )}
      </div>
      <div className="relative z-10 h-full flex flex-col items-center justify-center text-center px-6 gap-2">
        <div className={`text-3xl sm:text-5xl font-semibold tracking-tight ${still ? "" : "intro-title"}`}>Welcome to</div>
        <div className={`text-5xl sm:text-7xl font-bold tracking-tight ${still ? "" : "intro-title intro-title--2"}`}>
          Groov<span className="text-[oklch(0.8_0.14_178)]">arr</span> v2
        </div>
        {still && <p className="mt-4 max-w-md text-white/80">A new look, a dashboard, and recommendations. Your library and settings are untouched.</p>}
      </div>
      <div className="absolute right-4 top-4 z-20 flex gap-2">
        <Button variant="secondary" size="sm" onPress={onDone}>
          {still ? "Continue" : "Skip"}
        </Button>
      </div>
      {still && (
        <div className="absolute bottom-10 inset-x-0 flex justify-center z-20">
          <Button onPress={onDone}>Continue</Button>
        </div>
      )}
    </div>
  );
}

type Step = "start" | "discover" | "look" | "dashboard";
const STEPS: Step[] = ["start", "discover", "look", "dashboard"];

type Draft = Pick<
  Settings,
  | "discover_enabled"
  | "appearance_theme"
  | "appearance_reduce_effects"
  | "appearance_background"
  | "dashboard_show_discover"
  | "dashboard_discover_count"
>;
const STEP_KEYS: Record<Exclude<Step, "start">, (keyof Draft)[]> = {
  discover: ["discover_enabled"],
  look: ["appearance_theme", "appearance_reduce_effects", "appearance_background"],
  dashboard: ["dashboard_show_discover", "dashboard_discover_count"],
};

export function WelcomeWizard({ open, onClose, markDone }: { open: boolean; onClose: () => void; markDone: boolean }) {
  const qc = useQueryClient();
  const toast = useToast();
  const appearance = useAppearance();
  const settings = useQuery({ queryKey: ["settings"], queryFn: api.settings, enabled: open });
  const [step, setStep] = useState<Step>("start");
  const [draft, setDraft] = useState<Draft | null>(null);

  useEffect(() => {
    if (open && settings.data && !draft) {
      const s = settings.data.settings;
      setDraft({
        discover_enabled: s.discover_enabled,
        appearance_theme: s.appearance_theme,
        appearance_reduce_effects: s.appearance_reduce_effects,
        appearance_background: s.appearance_background,
        dashboard_show_discover: s.dashboard_show_discover,
        dashboard_discover_count: s.dashboard_discover_count,
      });
    }
    if (!open) {
      setDraft(null);
      setStep("start");
    }
  }, [open, settings.data, draft]);

  const defaults = settings.data?.defaults;
  const finish = useMutation({
    mutationFn: async (values: Partial<Draft>) => {
      await api.saveSettings(values);
      if (markDone) await api.setFlags({ v2_intro_seen: true, v2_wizard_done: true });
    },
    onSuccess: (_d, values) => {
      appearance.set({
        ...(values.appearance_theme ? { theme: values.appearance_theme as ThemePref } : {}),
        ...(values.appearance_reduce_effects !== undefined ? { reduce: values.appearance_reduce_effects } : {}),
        ...(values.appearance_background ? { background: values.appearance_background as BackgroundStyle } : {}),
      });
      qc.invalidateQueries({ queryKey: ["settings"] });
      qc.invalidateQueries({ queryKey: ["auth"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      toast.success("Welcome to Groovarr v2: settings saved");
      onClose();
    },
    onError: (e) => toast.error(e),
  });

  if (!open) return null;
  const defaultsDraft = (): Draft | null =>
    defaults
      ? {
          discover_enabled: defaults.discover_enabled,
          appearance_theme: defaults.appearance_theme,
          appearance_reduce_effects: defaults.appearance_reduce_effects,
          appearance_background: defaults.appearance_background,
          dashboard_show_discover: defaults.dashboard_show_discover,
          dashboard_discover_count: defaults.dashboard_discover_count,
        }
      : null;
  const idx = STEPS.indexOf(step);
  const set = (patch: Partial<Draft>) => {
    setDraft((d) => (d ? { ...d, ...patch } : d));
    // theme and effects apply live so people can see the result
    appearance.set({
      ...(patch.appearance_theme ? { theme: patch.appearance_theme as ThemePref } : {}),
      ...(patch.appearance_reduce_effects !== undefined ? { reduce: patch.appearance_reduce_effects } : {}),
      ...(patch.appearance_background ? { background: patch.appearance_background as BackgroundStyle } : {}),
    });
  };
  const useStepDefaults = () => {
    const d = defaultsDraft();
    if (!d || step === "start") return;
    const patch: Partial<Draft> = {};
    for (const k of STEP_KEYS[step]) (patch as Record<string, unknown>)[k] = d[k];
    set(patch);
  };
  const next = () => setStep(STEPS[Math.min(idx + 1, STEPS.length - 1)]);

  const footer =
    step === "start" ? (
      <>
        <Button variant="secondary" isDisabled={!defaultsDraft() || finish.isPending} onPress={() => { const d = defaultsDraft(); if (d) finish.mutate(d); }}>
          Finish with defaults
        </Button>
        <Button onPress={next}>Customize</Button>
      </>
    ) : (
      <>
        <Button variant="ghost" onPress={() => setStep(STEPS[idx - 1])}>Back</Button>
        <Button variant="secondary" onPress={useStepDefaults}>Use defaults</Button>
        {idx < STEPS.length - 1 ? (
          <Button onPress={next}>Next</Button>
        ) : (
          <Button isDisabled={!draft || finish.isPending} onPress={() => draft && finish.mutate(draft)}>Finish</Button>
        )}
      </>
    );

  return (
    <Modal open onClose={() => { if (!finish.isPending) onClose(); }} title={<span className="flex items-center gap-2"><Sparkles className="h-5 w-5 text-accent" /> Groovarr v2 setup</span>} footer={footer}>
      {!draft ? (
        <div className="text-sm text-muted">Loading…</div>
      ) : step === "start" ? (
        <div className="space-y-2 text-sm">
          <p>Groovarr v2 adds a few new options. Everything you already configured stays exactly as it was.</p>
          <p className="text-muted">Finish with defaults to keep v2 conservative (Discover off, dark theme), or customize the three new areas.</p>
        </div>
      ) : step === "discover" ? (
        <div className="space-y-3">
          <Toggle
            checked={draft.discover_enabled}
            onChange={(v) => set({ discover_enabled: v })}
            label="Enable Discover"
            description="Daily recommendations from ListenBrainz and MusicBrainz, resolved on Spotify. Slow and polite, no account or API key needed. Off by default."
          />
        </div>
      ) : step === "look" ? (
        <div className="space-y-4">
          <SelectField label="Theme" value={draft.appearance_theme} onChange={(v) => set({ appearance_theme: v as ThemePref })}
            options={[{ value: "dark", label: "Dark" }, { value: "light", label: "Light" }, { value: "system", label: "Match system" }]} />
          <SelectField label="Background" value={draft.appearance_background} onChange={(v) => set({ appearance_background: v as BackgroundStyle })}
            options={[{ value: "adaptive", label: "Adaptive (follows cover art)" }, { value: "gradient", label: "Gradient" }, { value: "solid", label: "Solid" }]} />
          <Toggle checked={draft.appearance_reduce_effects} onChange={(v) => set({ appearance_reduce_effects: v })} label="Reduce effects"
            description="No blur or animation, solid surfaces. Turned on automatically on low-power devices." />
        </div>
      ) : (
        <div className="space-y-4">
          <Toggle checked={draft.dashboard_show_discover} onChange={(v) => set({ dashboard_show_discover: v })} label="Show the Discover row on the dashboard" />
          <SelectField label="Recommendations on the dashboard" value={String(draft.dashboard_discover_count)}
            onChange={(v) => set({ dashboard_discover_count: Number(v) })}
            options={[4, 6, 8, 12, 16, 24].map((n) => ({ value: String(n), label: String(n) }))} />
        </div>
      )}
    </Modal>
  );
}

/** Shows the intro and wizard once per admin after the upgrade, and on demand via openWelcome(). */
export function WelcomeGate({ auth }: { auth: AuthStatus }) {
  const { effectsOff } = useAppearance();
  const qc = useQueryClient();
  const first = !!auth.flags && !auth.flags.v2_intro_seen && auth.setup_complete;
  const [phase, setPhase] = useState<"none" | "intro" | "wizard">(first ? "intro" : "none");
  const [replay, setReplay] = useState(false);

  useEffect(() => {
    const on = (e: Event) => {
      setReplay(true);
      setPhase((e as CustomEvent<WelcomeMode>).detail);
    };
    window.addEventListener(EVENT, on);
    return () => window.removeEventListener(EVENT, on);
  }, []);

  const introDone = useCallback(() => {
    if (replay) return setPhase("none");
    void api.setFlags({ v2_intro_seen: true }).then(() => qc.invalidateQueries({ queryKey: ["auth"] })).catch(() => undefined);
    setPhase("wizard");
  }, [replay, qc]);

  if (phase === "intro") return <Intro still={effectsOff} onDone={introDone} />;
  if (phase === "wizard") return <WelcomeWizard open markDone={!replay} onClose={() => { setPhase("none"); setReplay(false); }} />;
  return null;
}

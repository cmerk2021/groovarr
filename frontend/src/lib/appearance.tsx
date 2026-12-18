import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type ThemePref = "dark" | "light" | "system";
export type BackgroundStyle = "adaptive" | "gradient" | "solid";

export interface Appearance {
  theme: ThemePref;
  reduce: boolean;
  background: BackgroundStyle;
}

const KEY = "groovarr.appearance";
const DEFAULT: Appearance = { theme: "dark", reduce: false, background: "adaptive" };

function read(): Appearance {
  try {
    return { ...DEFAULT, ...(JSON.parse(localStorage.getItem(KEY) || "{}") as Partial<Appearance>) };
  } catch {
    return DEFAULT;
  }
}

/** Automatic low-power fallback: weak devices, data saver, or the OS asking for less motion/transparency. */
export function detectLowPower(): string | null {
  if (typeof window === "undefined") return null;
  const mq = (q: string) => window.matchMedia?.(q).matches;
  if (mq("(prefers-reduced-motion: reduce)")) return "your system prefers reduced motion";
  if (mq("(prefers-reduced-transparency: reduce)")) return "your system prefers reduced transparency";
  const nav = navigator as Navigator & { deviceMemory?: number; connection?: { saveData?: boolean } };
  if (nav.connection?.saveData) return "data saver is on";
  if (nav.deviceMemory !== undefined && nav.deviceMemory <= 2) return "this device has little memory";
  if (nav.hardwareConcurrency !== undefined && nav.hardwareConcurrency <= 2) return "this device has few CPU cores";
  return null;
}

interface Ctx extends Appearance {
  set: (patch: Partial<Appearance>) => void;
  /** reason string when the automatic low-power fallback is active */
  lowPower: string | null;
  /** true when blur/animation are off (user choice or automatic) */
  effectsOff: boolean;
  resolvedTheme: "dark" | "light";
}

const AppearanceContext = createContext<Ctx | null>(null);

export function AppearanceProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<Appearance>(read);
  const [lowPower] = useState(detectLowPower);
  const [systemLight, setSystemLight] = useState(() => window.matchMedia("(prefers-color-scheme: light)").matches);

  useEffect(() => {
    const m = window.matchMedia("(prefers-color-scheme: light)");
    const on = () => setSystemLight(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);

  const resolvedTheme: "dark" | "light" = state.theme === "system" ? (systemLight ? "light" : "dark") : state.theme;
  const effectsOff = state.reduce || lowPower !== null;

  useEffect(() => {
    const h = document.documentElement;
    h.classList.remove("dark", "light");
    h.classList.add(resolvedTheme);
    h.setAttribute("data-theme", resolvedTheme);
    h.classList.toggle("reduce-effects", effectsOff);
  }, [resolvedTheme, effectsOff]);

  const set = useCallback((patch: Partial<Appearance>) => {
    setState((prev) => {
      const next = { ...prev, ...patch };
      try {
        localStorage.setItem(KEY, JSON.stringify(next));
      } catch {
        /* ignore */
      }
      return next;
    });
  }, []);

  const value = useMemo<Ctx>(
    () => ({ ...state, set, lowPower, effectsOff, resolvedTheme }),
    [state, set, lowPower, effectsOff, resolvedTheme],
  );
  return <AppearanceContext.Provider value={value}>{children}</AppearanceContext.Provider>;
}

export function useAppearance(): Ctx {
  const c = useContext(AppearanceContext);
  if (!c) throw new Error("useAppearance outside AppearanceProvider");
  return c;
}

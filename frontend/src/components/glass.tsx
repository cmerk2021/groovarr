import { Popover } from "@heroui/react";
import { createContext, useContext, useEffect, useMemo, useState, type ComponentProps, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { paletteFor, themePalette, type Palette, type ThemeColor } from "../lib/colors";
import { useAppearance } from "../lib/appearance";

/** Translucent card with backdrop blur, soft border and a highlight edge (tokens live in index.css). */
export function GlassCard({
  children,
  className = "",
  hover = false,
  strong = false,
  ...rest
}: { children: ReactNode; className?: string; hover?: boolean; strong?: boolean } & Omit<ComponentProps<"div">, "children" | "className">) {
  return (
    <div {...rest} className={`glass rounded-2xl ${strong ? "glass-strong" : ""} ${hover ? "glass-hover" : ""} ${className}`}>
      {children}
    </div>
  );
}

/** HeroUI Popover with a glass dialog surface. */
export function GlassPopover({
  trigger,
  children,
  placement = "bottom",
  isOpen,
  onOpenChange,
  className = "",
}: {
  trigger: ReactNode;
  children: ReactNode;
  placement?: "top" | "bottom" | "left" | "right";
  isOpen?: boolean;
  onOpenChange?: (open: boolean) => void;
  className?: string;
}) {
  return (
    <Popover isOpen={isOpen} onOpenChange={onOpenChange}>
      <Popover.Trigger>{trigger}</Popover.Trigger>
      <Popover.Content placement={placement} className="glass glass-strong rounded-2xl">
        <Popover.Dialog className={`p-4 ${className}`}>{children}</Popover.Dialog>
      </Popover.Content>
    </Popover>
  );
}

// ------------------------------------------------------------------ adaptive background

interface BackdropCtx {
  setCover: (url: string | null) => void;
  setTheme: (c: ThemeColor | null) => void;
}
const BackdropContext = createContext<BackdropCtx | null>(null);

const PAGE_THEME: Record<string, ThemeColor> = {
  "/discover": "violet",
  "/queue": "blue",
  "/approvals": "amber",
  "/wanted": "amber",
  "/library": "green",
  "/files": "teal",
  "/tasks": "blue",
  "/logs": "violet",
  "/about": "violet",
};

/** Theme colour of a route (pages can override with useBackdrop). */
export function pageTheme(pathname: string): ThemeColor {
  const hit = Object.keys(PAGE_THEME).find((p) => pathname === p || pathname.startsWith(p + "/"));
  return hit ? PAGE_THEME[hit] : "default";
}

export function BackdropProvider({ children }: { children: ReactNode }) {
  const { background, effectsOff } = useAppearance();
  const defaultTheme = pageTheme(useLocation().pathname);
  const [cover, setCover] = useState<string | null>(null);
  const [theme, setTheme] = useState<ThemeColor | null>(null);
  const [coverPalette, setCoverPalette] = useState<Palette | null>(null);

  useEffect(() => {
    let live = true;
    setCoverPalette(null);
    if (cover && background === "adaptive") void paletteFor(cover).then((p) => live && setCoverPalette(p));
    return () => {
      live = false;
    };
  }, [cover, background]);

  const palette = coverPalette ?? themePalette(theme ?? defaultTheme);
  const api = useMemo<BackdropCtx>(() => ({ setCover, setTheme }), []);
  return (
    <BackdropContext.Provider value={api}>
      <PageBackground palette={palette} style={background} off={effectsOff} />
      {children}
    </BackdropContext.Provider>
  );
}

/** Blurred, slowly drifting gradient behind all content. */
export function PageBackground({ palette, style, off }: { palette: Palette; style: "adaptive" | "gradient" | "solid"; off: boolean }) {
  if (style === "solid" || off) return <div className="page-bg" aria-hidden />;
  return (
    <div
      className="page-bg"
      aria-hidden
      style={{ "--bg-c1": palette[0], "--bg-c2": palette[1], "--bg-c3": palette[2] } as React.CSSProperties}
    >
      <div className="page-bg__blob page-bg__blob--1" />
      <div className="page-bg__blob page-bg__blob--2" />
      <div className="page-bg__blob page-bg__blob--3" />
    </div>
  );
}

/** Pages call this to tint the background: from cover art (album/artist/track) or a theme colour. */
export function useBackdrop(opts: { cover?: string | null; theme?: ThemeColor }) {
  const ctx = useContext(BackdropContext);
  const { cover = null, theme = null } = opts;
  useEffect(() => {
    if (!ctx) return;
    ctx.setCover(cover);
    ctx.setTheme(theme);
    return () => {
      ctx.setCover(null);
      ctx.setTheme(null);
    };
  }, [ctx, cover, theme]);
}

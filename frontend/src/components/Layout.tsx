import { Button, Chip, Tooltip } from "@heroui/react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Compass, FolderTree, LayoutDashboard, Library, ListMusic, LogOut, Menu, PlusCircle, ScrollText, Settings as SettingsIcon, Info, Clock, Eye, ShieldCheck } from "lucide-react";
import { useState, type ReactNode } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { api, type AppStatus, type AuthStatus } from "../api";
import { useAppearance } from "../lib/appearance";
import { useLiveState } from "./events";
import { LyricsUpgradeGate } from "./LyricsUpgrade";
import { HEALTH_DOT, StatusDot } from "./status";
import { useToast } from "./toast";
import { Drawer, Notice } from "./ui";
import { WelcomeGate } from "./Welcome";

type Badge = "active" | "approvals";
const NAV_GROUPS: { title: string; items: { to: string; label: string; icon: ReactNode; badge?: Badge }[] }[] = [
  {
    title: "DOWNLOAD",
    items: [
      { to: "/", label: "Dashboard", icon: <LayoutDashboard className="h-4 w-4" /> },
      { to: "/add", label: "Add music", icon: <PlusCircle className="h-4 w-4" /> },
      { to: "/discover", label: "Discover", icon: <Compass className="h-4 w-4" /> },
      { to: "/queue", label: "Queue", icon: <ListMusic className="h-4 w-4" />, badge: "active" },
      { to: "/approvals", label: "Approvals", icon: <ShieldCheck className="h-4 w-4" />, badge: "approvals" },
      { to: "/wanted", label: "Wanted", icon: <Eye className="h-4 w-4" /> },
    ],
  },
  {
    title: "LIBRARY",
    items: [
      { to: "/library", label: "Library", icon: <Library className="h-4 w-4" /> },
      { to: "/files", label: "Files", icon: <FolderTree className="h-4 w-4" /> },
    ],
  },
  {
    title: "SYSTEM",
    items: [
      { to: "/tasks", label: "Tasks", icon: <Clock className="h-4 w-4" /> },
      { to: "/logs", label: "Logs", icon: <ScrollText className="h-4 w-4" /> },
      { to: "/settings", label: "Settings", icon: <SettingsIcon className="h-4 w-4" /> },
      { to: "/about", label: "About", icon: <Info className="h-4 w-4" /> },
    ],
  },
];

const ACTIVE_STATES = ["pending", "searching", "matching", "downloading", "processing"] as const;

function badgeCount(status: AppStatus | undefined, kind: Badge | undefined): number {
  if (!status || !kind) return 0;
  if (kind === "approvals") return status.counts.awaiting_approval ?? 0;
  return ACTIVE_STATES.reduce((n, s) => n + (status.counts[s] ?? 0), 0);
}

const SERVICE_LABELS = { slskd: "slskd", navidrome: "Navidrome", spotify: "Spotify" } as const;

function HealthDots({ status }: { status: AppStatus | undefined }) {
  const navigate = useNavigate();
  if (!status) return null;
  return (
    <div id="health-indicator" className="flex items-center gap-3 rounded-lg px-1.5 py-1 target:ring-2 target:ring-accent">
      {(Object.keys(SERVICE_LABELS) as (keyof typeof SERVICE_LABELS)[]).map((name) => {
        const h = status.health.services[name];
        const tip =
          `${SERVICE_LABELS[name]}: ${h.status}` +
          (h.message ? ` — ${h.message}` : "") +
          (h.retry_in != null && h.status !== "up" && h.status !== "unconfigured" ? ` (retry in ${h.retry_in}s)` : "");
        return (
          <Tooltip key={name}>
            <Tooltip.Trigger>
              <button
                type="button"
                className="flex items-center gap-1.5 text-xs text-muted hover:text-foreground"
                onClick={() => navigate("/settings?tab=connections")}
                aria-label={tip}
              >
                <StatusDot state={HEALTH_DOT[h.status]} />
                <span className="hidden sm:inline">{SERVICE_LABELS[name]}</span>
              </button>
            </Tooltip.Trigger>
            <Tooltip.Content>{tip}</Tooltip.Content>
          </Tooltip>
        );
      })}
    </div>
  );
}

function LiveIndicator() {
  const live = useLiveState();
  const map = {
    live: { state: "live", label: "Live" },
    connecting: { state: "wait", label: "Connecting" },
    reconnecting: { state: "wait", label: "Reconnecting…" },
  } as const;
  const m = map[live];
  return (
    <span className="flex items-center gap-1.5 text-xs text-muted" title="Live updates (Server-Sent Events)">
      <StatusDot state={m.state} />
      <span className="hidden md:inline">{m.label}</span>
    </span>
  );
}

function NavList({ status, onNavigate }: { status: AppStatus | undefined; onNavigate?: () => void }) {
  return (
    <nav aria-label="Main" className="flex flex-col gap-4 p-3">
      {NAV_GROUPS.map((g) => (
        <div key={g.title}>
          <div className="px-3 pb-1 text-[11px] font-semibold tracking-wider text-muted">{g.title}</div>
          <ul className="flex flex-col gap-0.5">
            {g.items.map((n) => {
              const count = badgeCount(status, n.badge);
              return (
                <li key={n.to}>
                  <NavLink
                    to={n.to}
                    end={n.to === "/"}
                    onClick={onNavigate}
                    className={({ isActive }) =>
                      `flex items-center gap-2.5 rounded-xl px-3 py-2 text-sm transition-colors ${
                        isActive ? "bg-accent/15 text-accent font-medium" : "text-foreground/80 hover:bg-default/60"
                      }`
                    }
                  >
                    {n.icon}
                    <span className="flex-1">{n.label}</span>
                    {count > 0 && (
                      <Chip size="sm" variant="soft" color={n.badge === "approvals" ? "warning" : "accent"}>
                        <Chip.Label>{count}</Chip.Label>
                      </Chip>
                    )}
                  </NavLink>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}

function Brand() {
  return (
    <div className="flex items-center gap-2 px-5 h-14 shrink-0">
      <img src="/favicon.svg" alt="" className="h-7 w-7" />
      <span className="text-lg font-bold tracking-tight">
        Groov<span className="text-accent">arr</span>
      </span>
    </div>
  );
}

export function Layout({ children, auth }: { children: ReactNode; auth: AuthStatus }) {
  const [open, setOpen] = useState(false);
  const location = useLocation();
  const qc = useQueryClient();
  const toast = useToast();
  const { effectsOff } = useAppearance();
  const status = useQuery({ queryKey: ["status"], queryFn: api.status, refetchInterval: 30000 });

  const logout = async () => {
    try {
      await api.logout();
    } catch (e) {
      toast.error(e);
    }
    qc.clear();
    qc.invalidateQueries({ queryKey: ["auth"] });
  };

  const disk = status.data?.health.disk;

  return (
    <>
      <div className="flex h-dvh">
        <aside className="hidden lg:flex w-60 shrink-0 flex-col glass glass-strong m-3 mr-0 rounded-2xl overflow-y-auto">
          <Brand />
          <NavList status={status.data} />
          <div className="mt-auto p-4 text-[11px] text-muted">Groovarr {status.data?.version ?? auth.app_version ?? ""}</div>
        </aside>
        <Drawer open={open} onClose={() => setOpen(false)} title="Groovarr" placement="left">
          <NavList status={status.data} onNavigate={() => setOpen(false)} />
        </Drawer>
        <div className="flex-1 flex flex-col min-w-0">
          <header className="glass glass-strong h-14 shrink-0 flex items-center gap-3 px-4 m-3 mb-0 rounded-2xl">
            <Button isIconOnly variant="ghost" size="sm" className="lg:hidden" aria-label="Open menu" onPress={() => setOpen(true)}>
              <Menu className="h-5 w-5" />
            </Button>
            <div className="lg:hidden font-semibold">Groovarr</div>
            {status.data?.health.mock && (
              <Chip size="sm" variant="soft" color="accent">
                <Chip.Label>Demo mode (mock services)</Chip.Label>
              </Chip>
            )}
            <div className="flex-1" />
            <HealthDots status={status.data} />
            <LiveIndicator />
            <div className="hidden sm:block text-xs text-muted border-l border-separator pl-3">{auth.username}</div>
            <Button isIconOnly variant="ghost" size="sm" aria-label="Log out" onPress={logout}>
              <LogOut className="h-4 w-4" />
            </Button>
          </header>
          <div className="px-3 pt-3 space-y-3 empty:hidden">
            {auth.upgrade_error && (
              <Notice kind="bad" title="The v2 upgrade could not be completed">
                {auth.upgrade_error} Groovarr kept your previous database, so everything still works as in v1. See About for details.
              </Notice>
            )}
            {disk?.low && (
              <Notice kind="bad" title="Low disk space">
                {`New downloads are paused until at least ${disk.threshold_gb} GB is free on ${disk.paths
                  .filter((p) => p.low)
                  .map((p) => `${p.path} (${p.free_gb ?? "?"} GB free)`)
                  .join(", ")}.`}
              </Notice>
            )}
          </div>
          <LyricsUpgradeGate />
          <main className="flex-1 overflow-y-auto">
            <div key={location.pathname} className={`mx-auto max-w-7xl p-4 md:p-6 ${effectsOff ? "" : "page-enter"}`}>
              {children}
            </div>
          </main>
        </div>
      </div>
      <WelcomeGate auth={auth} />
    </>
  );
}


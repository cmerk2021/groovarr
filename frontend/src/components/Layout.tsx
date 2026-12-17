import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LogOut, Menu, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { SideNav } from "../dh/side-nav";
import { Status, type StatusState } from "../dh/status-dot";
import { api, type AppStatus, type ServiceHealth } from "../api";
import { Alert } from "../dh/alert";
import { Badge } from "../dh/badge";
import { useLiveState } from "./events";
import { LyricsUpgradeGate } from "./LyricsUpgrade";
import { useToast } from "./toast";

const NAV_GROUPS: { title: string; items: { to: string; label: string; badge?: "active" | "approvals" }[] }[] = [
  {
    title: "DOWNLOAD",
    items: [
      { to: "/", label: "Search" },
      { to: "/queue", label: "Queue", badge: "active" },
      { to: "/approvals", label: "Approvals", badge: "approvals" },
      { to: "/wanted", label: "Wanted" },
    ],
  },
  {
    title: "LIBRARY",
    items: [
      { to: "/library", label: "Library" },
      { to: "/files", label: "Files" },
    ],
  },
  {
    title: "SYSTEM",
    items: [
      { to: "/tasks", label: "Tasks" },
      { to: "/logs", label: "Logs" },
      { to: "/settings", label: "Settings" },
    ],
  },
];
const NAV_PATHS = NAV_GROUPS.flatMap((g) => g.items.map((i) => i.to));

/** Detail pages (artist/album/track/playlist) belong to the Search flow. */
function currentNav(pathname: string): string | undefined {
  const exact = NAV_PATHS.filter((p) => p !== "/").find((p) => pathname === p || pathname.startsWith(p + "/"));
  if (exact) return exact;
  return pathname === "/" || /^\/(artist|album|track|playlist)\//.test(pathname) ? "/" : undefined;
}

const ACTIVE_STATES = ["pending", "searching", "matching", "downloading", "processing"] as const;

function badgeCount(status: AppStatus | undefined, kind: "active" | "approvals" | undefined): number {
  if (!status || !kind) return 0;
  if (kind === "approvals") return status.counts.awaiting_approval ?? 0;
  return ACTIVE_STATES.reduce((n, s) => n + (status.counts[s] ?? 0), 0);
}

const DOT_STATE: Record<ServiceHealth["status"], StatusState> = {
  up: "live",
  down: "down",
  error: "down",
  unconfigured: "off",
  unknown: "wait",
};

const SERVICE_LABELS = { slskd: "slskd", navidrome: "Navidrome", spotify: "Spotify" } as const;

function HealthDots({ status }: { status: AppStatus | undefined }) {
  const navigate = useNavigate();
  if (!status) return null;
  return (
    <div className="flex items-center gap-3">
      {(Object.keys(SERVICE_LABELS) as (keyof typeof SERVICE_LABELS)[]).map((name) => {
        const h = status.health.services[name];
        const tip =
          `${SERVICE_LABELS[name]}: ${h.status}` +
          (h.message ? ` — ${h.message}` : "") +
          (h.retry_in != null && h.status !== "up" && h.status !== "unconfigured" ? ` (retry in ${h.retry_in}s)` : "");
        return (
          <Status key={name} state={DOT_STATE[h.status]} title={tip} onClick={() => navigate("/settings?tab=connections")}>
            <span className="hidden sm:inline">{SERVICE_LABELS[name]}</span>
          </Status>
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
    <Status state={m.state} title="Live updates (Server-Sent Events)">
      <span className="hidden md:inline">{m.label}</span>
    </Status>
  );
}

export function Layout({ children, username, mock }: { children: ReactNode; username: string | null; mock: boolean }) {
  const [open, setOpen] = useState(false);
  const location = useLocation();
  const qc = useQueryClient();
  const toast = useToast();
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

  const navigate = useNavigate();
  const groups = NAV_GROUPS.map((g) => ({
    title: g.title,
    items: g.items.map((n) => {
      const count = badgeCount(status.data, n.badge);
      return { href: n.to, label: n.label, tag: count > 0 ? count : undefined };
    }),
  }));
  const sidebar = (
    <div className="p-3">
      <SideNav
        groups={groups}
        current={currentNav(location.pathname)}
        onNavigate={(href, e) => {
          e.preventDefault();
          setOpen(false);
          navigate(href);
        }}
        label="Main"
      />
    </div>
  );

  const disk = status.data?.health.disk;

  return (
    <div className="flex h-full">
      <aside className="hidden lg:flex w-56 shrink-0 flex-col bg-base-900 border-r border-base-800">
        <Brand />
        {sidebar}
        <div className="mt-auto p-3 text-[11px] text-slate-500">Groovarr {status.data?.version ?? ""}</div>
      </aside>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden bg-black/60" onClick={() => setOpen(false)}>
          <aside className="w-60 h-full bg-base-900 border-r border-base-800" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between pr-2">
              <Brand />
              <button className="btn-ghost btn-sm" onClick={() => setOpen(false)} aria-label="Close menu">
                <X className="h-4 w-4" />
              </button>
            </div>
            {sidebar}
          </aside>
        </div>
      )}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-14 shrink-0 flex items-center gap-3 px-4 bg-base-900 border-b border-base-800">
          <button className="btn-ghost btn-sm lg:hidden" onClick={() => setOpen(true)} aria-label="Open menu">
            <Menu className="h-5 w-5" />
          </button>
          <div className="lg:hidden font-semibold text-slate-100">Groovarr</div>
          {mock && (
            <Badge tone="violet" title="GROOVARR_MOCK_SERVICES=true">
              Demo mode (mock services)
            </Badge>
          )}
          <div className="flex-1" />
          <HealthDots status={status.data} />
          <LiveIndicator />
          <div className="hidden sm:block text-xs text-faint border-l border-base-700 pl-3">{username}</div>
          <button className="btn-ghost btn-sm" onClick={logout} title="Log out">
            <LogOut className="h-4 w-4" />
          </button>
        </header>
        {disk?.low && (
          <div className="px-4 pt-3">
            <Alert kind="bad" title="Low disk space">
              {`New downloads are paused until at least ${disk.threshold_gb} GB is free on ${disk.paths
                .filter((p) => p.low)
                .map((p) => `${p.path} (${p.free_gb ?? "?"} GB free)`)
                .join(", ")}.`}
            </Alert>
          </div>
        )}
        <LyricsUpgradeGate />
        <main key={location.pathname} className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-7xl p-4 md:p-6">{children}</div>
        </main>
      </div>
    </div>
  );
}

function Brand() {
  return (
    <div className="flex items-center gap-2 px-4 h-14">
      <img src="/favicon.svg" alt="" className="h-7 w-7" />
      <span className="text-lg font-bold tracking-tight text-slate-100">
        Groov<span className="text-accent">arr</span>
      </span>
    </div>
  );
}

import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  CheckSquare,
  Eye,
  FileText,
  FolderTree,
  Library as LibraryIcon,
  ListMusic,
  LogOut,
  Menu,
  Search,
  Settings as SettingsIcon,
  HardDrive,
  X,
} from "lucide-react";
import { useState, type ReactNode } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { api, type AppStatus, type ServiceHealth } from "../api";
import { useLiveState } from "./events";
import { useToast } from "./toast";

const NAV = [
  { to: "/", label: "Search", icon: Search, end: true },
  { to: "/queue", label: "Queue", icon: ListMusic, badge: "active" as const },
  { to: "/approvals", label: "Approvals", icon: CheckSquare, badge: "approvals" as const },
  { to: "/wanted", label: "Wanted", icon: Eye },
  { to: "/library", label: "Library", icon: LibraryIcon },
  { to: "/files", label: "Files", icon: FolderTree },
  { to: "/tasks", label: "Tasks", icon: Activity },
  { to: "/logs", label: "Logs", icon: FileText },
  { to: "/settings", label: "Settings", icon: SettingsIcon },
];

const ACTIVE_STATES = ["pending", "searching", "matching", "downloading", "processing"] as const;

function badgeCount(status: AppStatus | undefined, kind: "active" | "approvals" | undefined): number {
  if (!status || !kind) return 0;
  if (kind === "approvals") return status.counts.awaiting_approval ?? 0;
  return ACTIVE_STATES.reduce((n, s) => n + (status.counts[s] ?? 0), 0);
}

const DOT: Record<ServiceHealth["status"], string> = {
  up: "bg-emerald-400",
  down: "bg-red-500",
  error: "bg-red-500",
  unconfigured: "bg-slate-500",
  unknown: "bg-amber-400",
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
          <button
            key={name}
            type="button"
            title={tip}
            onClick={() => navigate("/settings?tab=connections")}
            className="flex items-center gap-1.5 text-xs text-slate-300 hover:text-white"
          >
            <span className={`h-2.5 w-2.5 rounded-full ${DOT[h.status]} ${h.status === "up" ? "" : "animate-pulse"}`} />
            <span className="hidden sm:inline">{SERVICE_LABELS[name]}</span>
          </button>
        );
      })}
    </div>
  );
}

function LiveIndicator() {
  const live = useLiveState();
  const map = {
    live: { cls: "bg-emerald-400", label: "Live" },
    connecting: { cls: "bg-amber-400 animate-pulse", label: "Connecting" },
    reconnecting: { cls: "bg-amber-400 animate-pulse", label: "Reconnecting…" },
  } as const;
  const m = map[live];
  return (
    <span className="flex items-center gap-1.5 text-xs text-slate-400" title="Live updates (Server-Sent Events)">
      <span className={`h-2 w-2 rounded-full ${m.cls}`} />
      <span className="hidden md:inline">{m.label}</span>
    </span>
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

  const sidebar = (
    <nav className="flex flex-col gap-0.5 p-2">
      {NAV.map((n) => {
        const count = badgeCount(status.data, n.badge);
        return (
          <NavLink
            key={n.to}
            to={n.to}
            end={n.end}
            onClick={() => setOpen(false)}
            className={({ isActive }) =>
              `flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors ${
                isActive ? "bg-accent-muted text-accent" : "text-slate-300 hover:bg-base-800 hover:text-white"
              }`
            }
          >
            <n.icon className="h-4 w-4" />
            <span className="flex-1">{n.label}</span>
            {count > 0 && (
              <span
                className={`rounded-full px-1.5 text-[11px] font-semibold ${
                  n.badge === "approvals" ? "bg-amber-500 text-base-950" : "bg-base-600 text-slate-100"
                }`}
              >
                {count}
              </span>
            )}
          </NavLink>
        );
      })}
    </nav>
  );

  const disk = status.data?.health.disk;

  return (
    <div className="flex h-full">
      <aside className="hidden lg:flex w-56 shrink-0 flex-col bg-base-900 border-r border-base-700">
        <Brand />
        {sidebar}
        <div className="mt-auto p-3 text-[11px] text-slate-500">Groovarr {status.data?.version ?? ""}</div>
      </aside>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden bg-black/60" onClick={() => setOpen(false)}>
          <aside className="w-60 h-full bg-base-900 border-r border-base-700" onClick={(e) => e.stopPropagation()}>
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
        <header className="h-14 shrink-0 flex items-center gap-3 px-4 bg-base-900 border-b border-base-700">
          <button className="btn-ghost btn-sm lg:hidden" onClick={() => setOpen(true)} aria-label="Open menu">
            <Menu className="h-5 w-5" />
          </button>
          <div className="lg:hidden font-semibold text-slate-100">Groovarr</div>
          {mock && (
            <span className="chip bg-violet-600/25 text-violet-300" title="GROOVARR_MOCK_SERVICES=true">
              Demo mode (mock services)
            </span>
          )}
          <div className="flex-1" />
          <HealthDots status={status.data} />
          <LiveIndicator />
          <div className="hidden sm:block text-xs text-slate-500 border-l border-base-700 pl-3">{username}</div>
          <button className="btn-ghost btn-sm" onClick={logout} title="Log out">
            <LogOut className="h-4 w-4" />
          </button>
        </header>
        {disk?.low && (
          <div className="flex items-center gap-2 px-4 py-2 bg-red-900/40 border-b border-red-800 text-sm text-red-200">
            <HardDrive className="h-4 w-4 shrink-0" />
            <span>
              Low disk space — new downloads are paused until at least {disk.threshold_gb} GB is free on{" "}
              {disk.paths
                .filter((p) => p.low)
                .map((p) => `${p.path} (${p.free_gb ?? "?"} GB free)`)
                .join(", ")}
              .
            </span>
          </div>
        )}
        <main key={location.pathname} className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-7xl p-4 md:p-6">{children}</div>
        </main>
      </div>
    </div>
  );
}

function Brand() {
  return (
    <div className="flex items-center gap-2 px-4 h-14 border-b border-base-700 lg:border-b">
      <img src="/favicon.svg" alt="" className="h-7 w-7" />
      <span className="text-lg font-bold tracking-tight text-slate-100">
        Groov<span className="text-accent">arr</span>
      </span>
    </div>
  );
}

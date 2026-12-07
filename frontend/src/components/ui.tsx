import { AlertTriangle, Inbox, Loader2, X } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import type { ItemState } from "../api";

export function Spinner({ className = "h-4 w-4" }: { className?: string }) {
  return <Loader2 className={`animate-spin text-accent ${className}`} aria-label="Loading" />;
}

export function PageLoader() {
  return (
    <div className="flex items-center justify-center py-20">
      <Spinner className="h-8 w-8" />
    </div>
  );
}

export function EmptyState({ title, children, icon }: { title: string; children?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center text-center py-14 px-4 text-slate-400">
      <div className="mb-3 text-slate-500">{icon ?? <Inbox className="h-10 w-10" />}</div>
      <div className="text-base font-medium text-slate-300">{title}</div>
      {children && <div className="mt-1 text-sm max-w-md">{children}</div>}
    </div>
  );
}

export function ErrorBox({ error, title = "Something went wrong" }: { error: unknown; title?: string }) {
  const msg = error instanceof Error ? error.message : String(error);
  return (
    <div className="card border-red-800/70 bg-red-950/30 p-4 flex gap-3">
      <AlertTriangle className="h-5 w-5 text-red-400 shrink-0 mt-0.5" />
      <div>
        <div className="font-medium text-red-300">{title}</div>
        <div className="text-sm text-red-200/80 whitespace-pre-line mt-1">{msg}</div>
      </div>
    </div>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3 mb-5">
      <div>
        <h1 className="text-2xl font-semibold text-slate-100">{title}</h1>
        {subtitle && <div className="text-sm text-slate-400 mt-0.5">{subtitle}</div>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

export const STATE_STYLES: Record<ItemState, { label: string; cls: string }> = {
  pending: { label: "Pending", cls: "bg-slate-600/40 text-slate-200" },
  searching: { label: "Searching", cls: "bg-sky-600/30 text-sky-300" },
  matching: { label: "Matching", cls: "bg-indigo-600/30 text-indigo-300" },
  awaiting_approval: { label: "Awaiting approval", cls: "bg-amber-500/25 text-amber-300" },
  downloading: { label: "Downloading", cls: "bg-blue-600/30 text-blue-300" },
  processing: { label: "Processing", cls: "bg-violet-600/30 text-violet-300" },
  completed: { label: "Completed", cls: "bg-emerald-600/30 text-emerald-300" },
  failed: { label: "Failed", cls: "bg-red-600/30 text-red-300" },
  unavailable: { label: "Unavailable", cls: "bg-orange-700/30 text-orange-300" },
  watching: { label: "Watching", cls: "bg-teal-600/30 text-teal-300" },
  cancelled: { label: "Cancelled", cls: "bg-zinc-700/50 text-zinc-400" },
};

export function StateBadge({ state, animate = true }: { state: ItemState; animate?: boolean }) {
  const s = STATE_STYLES[state] ?? { label: state, cls: "bg-base-700 text-slate-300" };
  const active = animate && (state === "searching" || state === "downloading" || state === "processing" || state === "matching");
  return (
    <span className={`chip gap-1 whitespace-nowrap ${s.cls}`}>
      {active && <span className="h-1.5 w-1.5 rounded-full bg-current animate-pulse" />}
      {s.label}
    </span>
  );
}

export function Badge({ children, tone = "slate", title }: { children: ReactNode; tone?: Tone; title?: string }) {
  return (
    <span className={`chip ${TONES[tone]}`} title={title}>
      {children}
    </span>
  );
}

type Tone = "slate" | "green" | "amber" | "red" | "blue" | "violet" | "teal";
const TONES: Record<Tone, string> = {
  slate: "bg-base-700 text-slate-300",
  green: "bg-emerald-600/25 text-emerald-300",
  amber: "bg-amber-500/20 text-amber-300",
  red: "bg-red-600/25 text-red-300",
  blue: "bg-blue-600/25 text-blue-300",
  violet: "bg-violet-600/25 text-violet-300",
  teal: "bg-teal-600/25 text-teal-300",
};

export function ProgressBar({ value, className = "" }: { value: number; className?: string }) {
  const v = Math.max(0, Math.min(100, value));
  return (
    <div className={`h-1.5 w-full rounded bg-base-700 overflow-hidden ${className}`}>
      <div className="h-full bg-accent transition-all duration-500" style={{ width: `${v}%` }} />
    </div>
  );
}

export function ConfirmButton({
  onConfirm,
  children,
  confirmLabel = "Confirm?",
  className = "btn-secondary btn-sm",
  disabled,
  title,
}: {
  onConfirm: () => void;
  children: ReactNode;
  confirmLabel?: string;
  className?: string;
  disabled?: boolean;
  title?: string;
}) {
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    if (!armed) return;
    const t = setTimeout(() => setArmed(false), 3500);
    return () => clearTimeout(t);
  }, [armed]);
  return (
    <button
      type="button"
      title={title}
      disabled={disabled}
      className={armed ? `${className} !bg-red-600 !text-white` : className}
      onClick={(e) => {
        e.stopPropagation();
        if (armed) {
          setArmed(false);
          onConfirm();
        } else setArmed(true);
      }}
    >
      {armed ? confirmLabel : children}
    </button>
  );
}

export function Modal({
  open,
  onClose,
  title,
  children,
  wide,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  children: ReactNode;
  wide?: boolean;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/60 p-4 overflow-y-auto" onClick={onClose}>
      <div
        className={`card w-full ${wide ? "max-w-4xl" : "max-w-lg"} mt-12 shadow-2xl`}
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
      >
        <div className="flex items-center justify-between border-b border-base-700 px-4 py-3">
          <div className="font-semibold text-slate-100">{title}</div>
          <button className="btn-ghost btn-sm" onClick={onClose} aria-label="Close">
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="p-4">{children}</div>
      </div>
    </div>
  );
}

export function Drawer({
  open,
  onClose,
  title,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  children: ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/50" onClick={onClose}>
      <aside
        className="h-full w-full max-w-3xl bg-base-900 border-l border-base-700 shadow-2xl flex flex-col"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
      >
        <div className="flex items-center justify-between border-b border-base-700 px-5 py-3">
          <div className="font-semibold text-slate-100 truncate">{title}</div>
          <button className="btn-ghost btn-sm" onClick={onClose} aria-label="Close">
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto p-5">{children}</div>
      </aside>
    </div>
  );
}

export function Toggle({
  checked,
  onChange,
  label,
  description,
  disabled,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: ReactNode;
  description?: ReactNode;
  disabled?: boolean;
}) {
  return (
    <label className={`flex items-start gap-3 ${disabled ? "opacity-50" : "cursor-pointer"}`}>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={`mt-0.5 relative inline-flex h-5 w-9 shrink-0 rounded-full transition-colors ${
          checked ? "bg-accent" : "bg-base-600"
        }`}
      >
        <span
          className={`absolute top-0.5 h-4 w-4 rounded-full bg-white transition-transform ${
            checked ? "translate-x-4" : "translate-x-0.5"
          }`}
        />
      </button>
      <span>
        <span className="text-sm text-slate-200">{label}</span>
        {description && <span className="block text-xs text-slate-500 mt-0.5">{description}</span>}
      </span>
    </label>
  );
}

export function Field({ label, help, children }: { label: ReactNode; help?: ReactNode; children: ReactNode }) {
  return (
    <div>
      <label className="label">{label}</label>
      {children}
      {help && <div className="help">{help}</div>}
    </div>
  );
}

export function Cover({ url, size = "h-12 w-12", rounded = "rounded" }: { url: string | null | undefined; size?: string; rounded?: string }) {
  return url ? (
    <img src={url} alt="" loading="lazy" className={`${size} ${rounded} object-cover bg-base-800 shrink-0`} />
  ) : (
    <div className={`${size} ${rounded} bg-base-800 shrink-0`} />
  );
}

export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
}: {
  tabs: { key: T; label: ReactNode }[];
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div className="flex gap-1 border-b border-base-700 mb-4 overflow-x-auto">
      {tabs.map((t) => (
        <button
          key={t.key}
          type="button"
          onClick={() => onChange(t.key)}
          className={`px-3 py-2 text-sm font-medium border-b-2 -mb-px whitespace-nowrap ${
            value === t.key
              ? "border-accent text-accent"
              : "border-transparent text-slate-400 hover:text-slate-200"
          }`}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function Pager({
  total,
  limit,
  offset,
  onChange,
}: {
  total: number;
  limit: number;
  offset: number;
  onChange: (offset: number) => void;
}) {
  if (total <= limit) return null;
  const page = Math.floor(offset / limit) + 1;
  const pages = Math.ceil(total / limit);
  return (
    <div className="flex items-center justify-end gap-2 mt-3 text-sm text-slate-400">
      <button className="btn-secondary btn-sm" disabled={page <= 1} onClick={() => onChange(Math.max(0, offset - limit))}>
        Previous
      </button>
      <span>
        Page {page} of {pages}
      </span>
      <button className="btn-secondary btn-sm" disabled={page >= pages} onClick={() => onChange(offset + limit)}>
        Next
      </button>
    </div>
  );
}

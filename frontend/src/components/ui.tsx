import { useEffect, useState, type ReactNode } from "react";
import type { ItemState } from "../api";
import { Alert } from "../dh/alert";
import { Badge as DhBadge, type BadgeTone } from "../dh/badge";
import { Dialog } from "../dh/dialog";
import { Drawer as DhDrawer } from "../dh/drawer";
import { EmptyState as DhEmptyState } from "../dh/empty-state";
import { Pagination } from "../dh/pagination";
import { ProgressBar as DhProgressBar } from "../dh/progress-bar";
import { Spinner as DhSpinner } from "../dh/spinner";
import { Tabs as DhTabs } from "../dh/tabs";
import { Toggle as DhToggle } from "../dh/toggle";

export type Tone = BadgeTone;

export function Spinner({ size = 16 }: { size?: number }) {
  return <DhSpinner size={size} />;
}

export function PageLoader() {
  return (
    <div className="flex items-center justify-center py-20">
      <Spinner size={32} />
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return <DhEmptyState title={title}>{children}</DhEmptyState>;
}

export function ErrorBox({ error, title = "Something went wrong" }: { error: unknown; title?: string }) {
  const msg = error instanceof Error ? error.message : String(error);
  return (
    <Alert kind="bad" title={title}>
      {msg}
    </Alert>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3 mb-6">
      <div>
        <h1 className="text-2xl font-medium tracking-tight text-fg">{title}</h1>
        {subtitle && <div className="text-sm text-muted mt-0.5">{subtitle}</div>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

export const STATE_STYLES: Record<ItemState, { label: string; tone: Tone }> = {
  pending: { label: "Pending", tone: "slate" },
  searching: { label: "Searching", tone: "sky" },
  matching: { label: "Matching", tone: "indigo" },
  awaiting_approval: { label: "Awaiting approval", tone: "amber" },
  downloading: { label: "Downloading", tone: "blue" },
  processing: { label: "Processing", tone: "violet" },
  completed: { label: "Completed", tone: "green" },
  failed: { label: "Failed", tone: "red" },
  unavailable: { label: "Unavailable", tone: "orange" },
  watching: { label: "Watching", tone: "teal" },
  cancelled: { label: "Cancelled", tone: "zinc" },
};

export function StateBadge({ state, animate = true }: { state: ItemState; animate?: boolean }) {
  const s = STATE_STYLES[state] ?? { label: state, tone: "slate" as Tone };
  const active = animate && (state === "searching" || state === "downloading" || state === "processing" || state === "matching");
  return (
    <DhBadge tone={s.tone} pulse={active}>
      {s.label}
    </DhBadge>
  );
}

export function Badge({ children, tone = "slate", title }: { children: ReactNode; tone?: Tone; title?: string }) {
  return (
    <DhBadge tone={tone} title={title}>
      {children}
    </DhBadge>
  );
}

export function ProgressBar({ value, className = "" }: { value: number; className?: string }) {
  return <DhProgressBar value={value} className={className} />;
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
  return (
    <Dialog open={open} onClose={onClose} title={title} size={wide ? "wide" : undefined}>
      {children}
    </Dialog>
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
  return (
    <DhDrawer open={open} onClose={onClose} title={title}>
      {children}
    </DhDrawer>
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
      <span className="mt-0.5 shrink-0" style={{ fontSize: 9 }}>
        <DhToggle checked={checked} onChange={onChange} disabled={disabled} />
      </span>
      <span>
        <span className="text-sm text-fg">{label}</span>
        {description && <span className="block text-xs text-faint mt-0.5">{description}</span>}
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
  return <DhTabs tabs={tabs} value={value} onChange={onChange} />;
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
    <div className="flex items-center justify-end mt-4">
      <Pagination total={pages} page={page} onChange={(p) => onChange((p - 1) * limit)} />
    </div>
  );
}

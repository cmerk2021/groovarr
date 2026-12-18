import {
  Alert,
  Button,
  Checkbox,
  Chip,
  Description,
  Drawer as HDrawer,
  EmptyState as HEmptyState,
  Label,
  ListBox,
  Modal as HModal,
  Pagination,
  ProgressBar as HProgressBar,
  Select,
  SearchField,
  Spinner as HSpinner,
  Switch,
  Tabs as HTabs,
} from "@heroui/react";
import { useEffect, useState, type ReactNode } from "react";
import type { ItemState } from "../api";

export type Tone = "slate" | "sky" | "indigo" | "blue" | "violet" | "amber" | "orange" | "green" | "teal" | "red" | "zinc";
type ChipColor = "default" | "accent" | "success" | "warning" | "danger";
const TONE_COLOR: Record<Tone, ChipColor> = {
  slate: "default",
  zinc: "default",
  sky: "accent",
  indigo: "accent",
  blue: "accent",
  violet: "accent",
  amber: "warning",
  orange: "warning",
  green: "success",
  teal: "success",
  red: "danger",
};

export function Spinner({ size = 16 }: { size?: number }) {
  return <HSpinner size={size >= 28 ? "lg" : size >= 20 ? "md" : "sm"} />;
}

export function PageLoader() {
  return (
    <div className="flex items-center justify-center py-20" role="status" aria-label="Loading">
      <HSpinner size="lg" />
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <HEmptyState className="py-12 text-center fade-in">
      <div className="font-medium text-foreground">{title}</div>
      {children && <div className="mt-1 text-sm text-muted">{children}</div>}
    </HEmptyState>
  );
}

export function ErrorBox({ error, title = "Something went wrong" }: { error: unknown; title?: string }) {
  const msg = error instanceof Error ? error.message : String(error);
  return (
    <Alert status="danger">
      <Alert.Indicator />
      <Alert.Content>
        <Alert.Title>{title}</Alert.Title>
        <Alert.Description>{msg}</Alert.Description>
      </Alert.Content>
    </Alert>
  );
}

/** Inline notice (kind: info | good | warn | bad) built on HeroUI Alert. */
export function Notice({ kind = "info", title, children }: { kind?: "info" | "good" | "warn" | "bad"; title?: ReactNode; children?: ReactNode }) {
  const status = { info: "accent", good: "success", warn: "warning", bad: "danger" }[kind] as "accent" | "success" | "warning" | "danger";
  return (
    <Alert status={status}>
      <Alert.Indicator />
      <Alert.Content>
        {title && <Alert.Title>{title}</Alert.Title>}
        {children && <Alert.Description>{children}</Alert.Description>}
      </Alert.Content>
    </Alert>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3 mb-6">
      <div className="min-w-0">
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {subtitle && <div className="text-sm text-muted mt-0.5">{subtitle}</div>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

export function SectionTitle({ children }: { children: ReactNode }) {
  return <h2 className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">{children}</h2>;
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

export function Badge({ children, tone = "slate", title, pulse }: { children: ReactNode; tone?: Tone; title?: string; pulse?: boolean }) {
  return (
    <Chip size="sm" variant="soft" color={TONE_COLOR[tone]} className="smooth-state" {...(title ? { title } : {})}>
      {pulse && <span className="pulse-dot inline-block h-1.5 w-1.5 rounded-full bg-current" />}
      <Chip.Label>{children}</Chip.Label>
    </Chip>
  );
}

export function StateBadge({ state, animate = true }: { state: ItemState; animate?: boolean }) {
  const s = STATE_STYLES[state] ?? { label: state, tone: "slate" as Tone };
  const active = animate && (state === "searching" || state === "downloading" || state === "processing" || state === "matching");
  return (
    <Badge tone={s.tone} pulse={active}>
      {s.label}
    </Badge>
  );
}

export function ProgressBar({ value, className = "", label }: { value: number; className?: string; label?: string }) {
  return (
    <HProgressBar value={Math.max(0, Math.min(100, value))} aria-label={label ?? "Progress"} className={className}>
      <HProgressBar.Track>
        <HProgressBar.Fill />
      </HProgressBar.Track>
    </HProgressBar>
  );
}

export function ConfirmButton({
  onConfirm,
  children,
  confirmLabel = "Confirm?",
  disabled,
  title,
}: {
  onConfirm: () => void;
  children: ReactNode;
  confirmLabel?: string;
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
    <Button
      size="sm"
      variant={armed ? "danger" : "secondary"}
      isDisabled={disabled}
      aria-label={title}
      onPress={() => {
        if (armed) {
          setArmed(false);
          onConfirm();
        } else setArmed(true);
      }}
    >
      {armed ? confirmLabel : children}
    </Button>
  );
}

export function Modal({
  open,
  onClose,
  title,
  children,
  wide,
  footer,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  children: ReactNode;
  wide?: boolean;
  footer?: ReactNode;
}) {
  return (
    <HModal>
      <HModal.Backdrop isOpen={open} onOpenChange={(o) => !o && onClose()}>
        <HModal.Container size={wide ? "lg" : "md"} scroll="inside">
          <HModal.Dialog>
            <HModal.CloseTrigger />
            <HModal.Header>
              <HModal.Heading>{title}</HModal.Heading>
            </HModal.Header>
            <HModal.Body>{children}</HModal.Body>
            {footer && <HModal.Footer>{footer}</HModal.Footer>}
          </HModal.Dialog>
        </HModal.Container>
      </HModal.Backdrop>
    </HModal>
  );
}

export function Drawer({
  open,
  onClose,
  title,
  children,
  placement = "right",
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  children: ReactNode;
  placement?: "left" | "right" | "bottom" | "top";
}) {
  return (
    <HDrawer>
      <HDrawer.Backdrop isOpen={open} onOpenChange={(o) => !o && onClose()}>
        <HDrawer.Content placement={placement}>
          <HDrawer.Dialog>
            <HDrawer.CloseTrigger />
            <HDrawer.Header>
              <HDrawer.Heading>{title}</HDrawer.Heading>
            </HDrawer.Header>
            <HDrawer.Body>{children}</HDrawer.Body>
          </HDrawer.Dialog>
        </HDrawer.Content>
      </HDrawer.Backdrop>
    </HDrawer>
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
    <Switch isSelected={checked} onChange={onChange} isDisabled={disabled} className="items-start">
      <Switch.Content>
        <Switch.Control>
          <Switch.Thumb />
        </Switch.Control>
        <Label>{label}</Label>
      </Switch.Content>
      {description && <Description>{description}</Description>}
    </Switch>
  );
}

export function CheckboxField({
  checked,
  onChange,
  label,
  disabled,
  title,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label?: ReactNode;
  disabled?: boolean;
  title?: string;
}) {
  return (
    <Checkbox isSelected={checked} onChange={onChange} isDisabled={disabled} aria-label={title ?? (typeof label === "string" ? label : "Select")}>
      <Checkbox.Content>
        <Checkbox.Control>
          <Checkbox.Indicator />
        </Checkbox.Control>
        {label}
      </Checkbox.Content>
    </Checkbox>
  );
}

export function Field({ label, help, children }: { label: ReactNode; help?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label>{label}</Label>
      {children}
      {help && <Description>{help}</Description>}
    </div>
  );
}

const ALL = "__all__";

export function SelectField({
  value,
  onChange,
  options,
  label,
  placeholder,
  className = "",
  disabled,
}: {
  value: string;
  onChange: (v: string) => void;
  options: { value: string; label: ReactNode }[];
  label: string;
  placeholder?: string;
  className?: string;
  disabled?: boolean;
}) {
  return (
    <Select
      aria-label={label}
      placeholder={placeholder}
      className={className}
      isDisabled={disabled}
      value={value === "" ? ALL : value}
      onChange={(k) => onChange(k === null || k === ALL ? "" : String(k))}
    >
      <Select.Trigger>
        <Select.Value />
        <Select.Indicator />
      </Select.Trigger>
      <Select.Popover>
        <ListBox>
          {options.map((o) => (
            <ListBox.Item key={o.value} id={o.value === "" ? ALL : o.value} textValue={typeof o.label === "string" ? o.label : o.value}>
              {o.label}
              <ListBox.ItemIndicator />
            </ListBox.Item>
          ))}
        </ListBox>
      </Select.Popover>
    </Select>
  );
}

export function Cover({ url, size = "h-12 w-12", rounded = "rounded-lg" }: { url: string | null | undefined; size?: string; rounded?: string }) {
  return url ? (
    <img src={url} alt="" loading="lazy" className={`${size} ${rounded} object-cover bg-default shrink-0`} />
  ) : (
    <div className={`${size} ${rounded} bg-default shrink-0`} />
  );
}

export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
  label = "Sections",
}: {
  tabs: { key: T; label: ReactNode }[];
  value: T;
  onChange: (v: T) => void;
  label?: string;
}) {
  return (
    <HTabs selectedKey={value} onSelectionChange={(k) => onChange(String(k) as T)} className="mb-4">
      <HTabs.ListContainer className="overflow-x-auto">
        <HTabs.List aria-label={label}>
          {tabs.map((t) => (
            <HTabs.Tab key={t.key} id={t.key}>
              {t.label}
              <HTabs.Indicator />
            </HTabs.Tab>
          ))}
        </HTabs.List>
      </HTabs.ListContainer>
    </HTabs>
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
  const shown = new Set([1, pages, page - 1, page, page + 1].filter((p) => p >= 1 && p <= pages));
  const list = [...shown].sort((a, b) => a - b);
  return (
    <Pagination className="mt-4 justify-end">
      <Pagination.Summary>
        {offset + 1}-{Math.min(total, offset + limit)} of {total}
      </Pagination.Summary>
      <Pagination.Content>
        <Pagination.Item>
          <Pagination.Previous isDisabled={page <= 1} onPress={() => onChange((page - 2) * limit)}>
            <Pagination.PreviousIcon />
          </Pagination.Previous>
        </Pagination.Item>
        {list.map((p, i) => (
          <Pagination.Item key={p}>
            {i > 0 && p - list[i - 1] > 1 && <Pagination.Ellipsis />}
            <Pagination.Link isActive={p === page} onPress={() => onChange((p - 1) * limit)}>
              {p}
            </Pagination.Link>
          </Pagination.Item>
        ))}
        <Pagination.Item>
          <Pagination.Next isDisabled={page >= pages} onPress={() => onChange(page * limit)}>
            <Pagination.NextIcon />
          </Pagination.Next>
        </Pagination.Item>
      </Pagination.Content>
    </Pagination>
  );
}

/** Search box (HeroUI SearchField) reporting plain strings. */
export function SearchInput({
  value,
  onChange,
  placeholder,
  label,
  className = "",
  autoFocus,
  large,
  onSubmit,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  label: string;
  className?: string;
  autoFocus?: boolean;
  large?: boolean;
  onSubmit?: (v: string) => void;
}) {
  return (
    <SearchField aria-label={label} value={value} onChange={onChange} onSubmit={onSubmit} autoFocus={autoFocus} className={className} fullWidth>
      <SearchField.Group className={large ? "min-h-12 text-base" : ""}>
        <SearchField.SearchIcon />
        <SearchField.Input placeholder={placeholder} />
        <SearchField.ClearButton />
      </SearchField.Group>
    </SearchField>
  );
}

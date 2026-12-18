import { Button, Input, buttonVariants } from "@heroui/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, Download, Play, RefreshCw, ScanLine } from "lucide-react";
import { useState } from "react";
import { api, type LogRecord, type TaskInfo } from "../api";
import { useToast } from "../components/toast";
import { GlassCard } from "../components/glass";
import { Badge, EmptyState, ErrorBox, PageHeader, PageLoader, SelectField, Spinner, Toggle } from "../components/ui";
import { absoluteTime, formatInterval, relativeTime } from "../lib/format";
import { useDebounced } from "../lib/hooks";

export function TasksPage() {
  const q = useQuery({ queryKey: ["tasks"], queryFn: api.tasks, refetchInterval: 15000 });
  const toast = useToast();
  const scan = useMutation({
    mutationFn: (s: "navidrome" | "slskd") => api.scan(s),
    onSuccess: (_d, s) => toast.success(`${s === "navidrome" ? "Navidrome" : "slskd share"} scan started`),
    onError: (e) => toast.error(e),
  });
  return (
    <div>
      <PageHeader
        title="Tasks"
        subtitle="Scheduled maintenance. Runs never overlap; intervals and toggles are saved."
        actions={
          <>
            <Button variant="secondary"  onPress={() => scan.mutate("navidrome")} isDisabled={scan.isPending}>
              <ScanLine className="h-4 w-4" /> Scan Navidrome
            </Button>
            <Button variant="secondary"  onPress={() => scan.mutate("slskd")} isDisabled={scan.isPending}>
              <ScanLine className="h-4 w-4" /> Rescan slskd shares
            </Button>
          </>
        }
      />
      {q.isLoading ? (
        <PageLoader />
      ) : q.error || !q.data ? (
        <ErrorBox error={q.error} />
      ) : (
        <div className="space-y-3">
          {q.data.tasks.map((t) => (
            <TaskCard key={t.name} task={t} />
          ))}
        </div>
      )}
    </div>
  );
}

const UNITS = [
  { label: "minutes", s: 60 },
  { label: "hours", s: 3600 },
  { label: "days", s: 86400 },
];

function bestUnit(seconds: number) {
  return [...UNITS].reverse().find((u) => seconds % u.s === 0) ?? UNITS[0];
}

function TaskCard({ task }: { task: TaskInfo }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const unit0 = bestUnit(task.interval_seconds);
  const [unit, setUnit] = useState(unit0.s);
  const [amount, setAmount] = useState(String(task.interval_seconds / unit0.s));
  const update = useMutation({
    mutationFn: (body: { enabled?: boolean; interval_seconds?: number }) => api.updateTask(task.name, body),
    onSuccess: (d) => {
      qc.setQueryData(["tasks"], d);
      toast.success("Task updated");
    },
    onError: (e) => toast.error(e),
  });
  const run = useMutation({
    mutationFn: () => api.runTask(task.name),
    onSuccess: () => {
      toast.info(`${task.title} started`);
      qc.invalidateQueries({ queryKey: ["tasks"] });
    },
    onError: (e) => toast.error(e),
  });
  const newInterval = Math.round(Number(amount) * unit);
  const intervalChanged = Number.isFinite(newInterval) && newInterval > 0 && newInterval !== task.interval_seconds;
  const statusTone = task.last_status === "ok" ? "green" : task.last_status === "error" ? "red" : "slate";
  return (
    <GlassCard>
      <div className="flex flex-wrap items-center gap-4 p-4">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="font-medium text-foreground">{task.title}</span>
            {task.running ? (
              <span className="flex items-center gap-1 text-xs text-accent">
                <Spinner size={12} /> running
              </span>
            ) : (
              task.last_status && <Badge tone={statusTone}>{task.last_status}</Badge>
            )}
          </div>
          <div className="text-xs text-muted mt-0.5">{task.description}</div>
          <div className="text-xs text-muted mt-1">
            Last run {relativeTime(task.last_run_at)}
            {task.last_duration != null && ` (${task.last_duration.toFixed(1)}s)`} · next{" "}
            {task.enabled ? <span title={absoluteTime(task.next_run_at)}>{relativeTime(task.next_run_at)}</span> : "— disabled"} · every{" "}
            {formatInterval(task.interval_seconds)}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Input
            className="w-20"
            type="number"
            min={1}
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            aria-label="Interval"
          />
          <SelectField
            label="Unit"
            className="w-32"
            value={String(unit)}
            onChange={(v) => setUnit(Number(v))}
            options={UNITS.map((u) => ({ value: String(u.s), label: u.label }))}
          />
          <Button variant="secondary" size="sm"
            
            isDisabled={!intervalChanged || update.isPending || newInterval < task.min_interval}
            aria-label={newInterval < task.min_interval ? `Minimum ${formatInterval(task.min_interval)}` : undefined}
            onPress={() => update.mutate({ interval_seconds: newInterval })}
          >
            Save
          </Button>
        </div>
        <Toggle checked={task.enabled} onChange={(v) => update.mutate({ enabled: v })} label="Enabled" />
        <Button size="sm"  onPress={() => run.mutate()} isDisabled={task.running || run.isPending}>
          <Play className="h-3.5 w-3.5" /> Run now
        </Button>
      </div>
      {task.last_log && (
        <div className="border-t border-separator">
          <Button variant="ghost" size="sm" className="m-2 text-xs" onPress={() => setOpen(!open)}>
            {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />} Last run log
          </Button>
          {open && (
            <pre className="mx-4 mb-4 max-h-72 overflow-auto rounded bg-default p-3 text-xs text-foreground whitespace-pre-wrap">
              {task.last_log}
            </pre>
          )}
        </div>
      )}
    </GlassCard>
  );
}

const LEVEL_STYLE: Record<string, string> = {
  DEBUG: "text-muted",
  INFO: "text-accent",
  WARNING: "text-warning",
  ERROR: "text-danger",
  CRITICAL: "text-danger font-bold",
};

export function LogsPage() {
  const [level, setLevel] = useState("INFO");
  const [itemId, setItemId] = useState("");
  const [search, setSearch] = useState("");
  const [auto, setAuto] = useState(true);
  const debounced = useDebounced(search, 300);
  const q = useQuery({
    queryKey: ["logs", level, itemId, debounced],
    queryFn: () =>
      api.logs({
        level,
        item_id: itemId && /^\d+$/.test(itemId) ? Number(itemId) : undefined,
        q: debounced || undefined,
        limit: 1000,
      }),
    refetchInterval: auto ? 3000 : false,
    placeholderData: (prev) => prev,
  });
  return (
    <div>
      <PageHeader
        title="Logs"
        subtitle="Recent log lines from memory (secrets are redacted). Full JSON logs go to the container's stdout."
        actions={
          <>
            <Button variant="secondary"  onPress={() => q.refetch()}>
              <RefreshCw className="h-4 w-4" /> Refresh
            </Button>
            <a className={buttonVariants({ variant: "primary" })} href="/api/diagnostics" download>
              <Download className="h-4 w-4" /> Download diagnostics
            </a>
          </>
        }
      />
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <SelectField
          label="Minimum level"
          className="w-44"
          value={level}
          onChange={(v) => setLevel(v || "INFO")}
          options={["DEBUG", "INFO", "WARNING", "ERROR"].map((l) => ({ value: l, label: `${l} and above` }))}
        />
        <Input className="w-32" aria-label="Item ID" placeholder="Item ID" value={itemId} onChange={(e) => setItemId(e.target.value.trim())} />
        <Input className="w-64" aria-label="Search messages" placeholder="Search messages" value={search} onChange={(e) => setSearch(e.target.value)} />
        <Toggle checked={auto} onChange={setAuto} label="Auto-refresh" />
      </div>
      <GlassCard className="overflow-hidden">
        {q.isLoading ? (
          <PageLoader />
        ) : q.error || !q.data ? (
          <div className="p-4">
            <ErrorBox error={q.error} />
          </div>
        ) : q.data.logs.length === 0 ? (
          <EmptyState title="No log lines match" />
        ) : (
          <div className="max-h-[70vh] overflow-auto font-mono text-xs">
            {q.data.logs.map((r) => (
              <LogLine key={r.seq} r={r} onItem={setItemId} />
            ))}
          </div>
        )}
      </GlassCard>
    </div>
  );
}

function LogLine({ r, onItem }: { r: LogRecord; onItem: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="border-b border-separator px-3 py-1 hover:bg-default/50">
      <div className="flex gap-3 cursor-pointer" onClick={() => r.exc && setOpen(!open)}>
        <span className="text-muted whitespace-nowrap">{new Date(r.ts).toLocaleTimeString()}</span>
        <span className={`w-16 shrink-0 ${LEVEL_STYLE[r.level] ?? ""}`}>{r.level}</span>
        <span className="text-muted w-40 shrink-0 truncate hidden md:inline" title={r.logger}>
          {r.logger.replace(/^groovarr\./, "")}
        </span>
        <span className="text-foreground break-all flex-1">{r.message}</span>
        {r.item_id !== undefined && (
          <Button
            variant="ghost"
            size="sm"
            className="text-accent whitespace-nowrap"
            onPress={() => {
              onItem(String(r.item_id));
            }}
          >
            item {r.item_id}
          </Button>
        )}
      </div>
      {open && r.exc && <pre className="mt-1 text-danger whitespace-pre-wrap">{r.exc}</pre>}
    </div>
  );
}

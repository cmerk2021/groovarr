import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, Download, Play, RefreshCw, ScanLine } from "lucide-react";
import { useState } from "react";
import { api, type LogRecord, type TaskInfo } from "../api";
import { useToast } from "../components/toast";
import { Badge, EmptyState, ErrorBox, PageHeader, PageLoader, Spinner, Toggle } from "../components/ui";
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
            <button className="btn-secondary" onClick={() => scan.mutate("navidrome")} disabled={scan.isPending}>
              <ScanLine className="h-4 w-4" /> Scan Navidrome
            </button>
            <button className="btn-secondary" onClick={() => scan.mutate("slskd")} disabled={scan.isPending}>
              <ScanLine className="h-4 w-4" /> Rescan slskd shares
            </button>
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
    <div className="card">
      <div className="flex flex-wrap items-center gap-4 p-4">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="font-medium text-slate-100">{task.title}</span>
            {task.running ? (
              <span className="flex items-center gap-1 text-xs text-accent">
                <Spinner className="h-3 w-3" /> running
              </span>
            ) : (
              task.last_status && <Badge tone={statusTone}>{task.last_status}</Badge>
            )}
          </div>
          <div className="text-xs text-slate-400 mt-0.5">{task.description}</div>
          <div className="text-xs text-slate-500 mt-1">
            Last run {relativeTime(task.last_run_at)}
            {task.last_duration != null && ` (${task.last_duration.toFixed(1)}s)`} · next{" "}
            {task.enabled ? <span title={absoluteTime(task.next_run_at)}>{relativeTime(task.next_run_at)}</span> : "— disabled"} · every{" "}
            {formatInterval(task.interval_seconds)}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <input
            className="input !w-20"
            type="number"
            min={1}
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            aria-label="Interval"
          />
          <select className="input !w-auto" value={unit} onChange={(e) => setUnit(Number(e.target.value))} aria-label="Unit">
            {UNITS.map((u) => (
              <option key={u.s} value={u.s}>
                {u.label}
              </option>
            ))}
          </select>
          <button
            className="btn-secondary btn-sm"
            disabled={!intervalChanged || update.isPending || newInterval < task.min_interval}
            title={newInterval < task.min_interval ? `Minimum ${formatInterval(task.min_interval)}` : undefined}
            onClick={() => update.mutate({ interval_seconds: newInterval })}
          >
            Save
          </button>
        </div>
        <Toggle checked={task.enabled} onChange={(v) => update.mutate({ enabled: v })} label="Enabled" />
        <button className="btn-primary btn-sm" onClick={() => run.mutate()} disabled={task.running || run.isPending}>
          <Play className="h-3.5 w-3.5" /> Run now
        </button>
      </div>
      {task.last_log && (
        <div className="border-t border-base-700">
          <button className="flex items-center gap-1 px-4 py-2 text-xs text-slate-400 hover:text-slate-200" onClick={() => setOpen(!open)}>
            {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />} Last run log
          </button>
          {open && (
            <pre className="mx-4 mb-4 max-h-72 overflow-auto rounded bg-base-950 p-3 text-xs text-slate-300 whitespace-pre-wrap">
              {task.last_log}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}

const LEVEL_STYLE: Record<string, string> = {
  DEBUG: "text-slate-500",
  INFO: "text-sky-300",
  WARNING: "text-amber-300",
  ERROR: "text-red-400",
  CRITICAL: "text-red-500",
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
            <button className="btn-secondary" onClick={() => q.refetch()}>
              <RefreshCw className="h-4 w-4" /> Refresh
            </button>
            <a className="btn-primary" href="/api/diagnostics" download>
              <Download className="h-4 w-4" /> Download diagnostics
            </a>
          </>
        }
      />
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <select className="input !w-auto" value={level} onChange={(e) => setLevel(e.target.value)}>
          {["DEBUG", "INFO", "WARNING", "ERROR"].map((l) => (
            <option key={l} value={l}>
              {l} and above
            </option>
          ))}
        </select>
        <input className="input !w-32" placeholder="Item ID" value={itemId} onChange={(e) => setItemId(e.target.value.trim())} />
        <input className="input !w-64" placeholder="Search messages" value={search} onChange={(e) => setSearch(e.target.value)} />
        <Toggle checked={auto} onChange={setAuto} label="Auto-refresh" />
      </div>
      <div className="card overflow-hidden">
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
      </div>
    </div>
  );
}

function LogLine({ r, onItem }: { r: LogRecord; onItem: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="border-b border-base-800 px-3 py-1 hover:bg-base-850">
      <div className="flex gap-3 cursor-pointer" onClick={() => r.exc && setOpen(!open)}>
        <span className="text-slate-500 whitespace-nowrap">{new Date(r.ts).toLocaleTimeString()}</span>
        <span className={`w-16 shrink-0 ${LEVEL_STYLE[r.level] ?? ""}`}>{r.level}</span>
        <span className="text-slate-500 w-40 shrink-0 truncate hidden md:inline" title={r.logger}>
          {r.logger.replace(/^groovarr\./, "")}
        </span>
        <span className="text-slate-200 break-all flex-1">{r.message}</span>
        {r.item_id !== undefined && (
          <button
            className="text-accent hover:underline whitespace-nowrap"
            onClick={(e) => {
              e.stopPropagation();
              onItem(String(r.item_id));
            }}
          >
            item {r.item_id}
          </button>
        )}
      </div>
      {open && r.exc && <pre className="mt-1 text-red-300 whitespace-pre-wrap">{r.exc}</pre>}
    </div>
  );
}

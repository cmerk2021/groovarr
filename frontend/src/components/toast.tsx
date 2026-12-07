import { CheckCircle2, Info, X, XCircle } from "lucide-react";
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

type ToastKind = "success" | "error" | "info";
interface Toast {
  id: number;
  kind: ToastKind;
  message: string;
}

interface ToastApi {
  success: (msg: string) => void;
  error: (msg: unknown) => void;
  info: (msg: string) => void;
}

const ToastContext = createContext<ToastApi | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const remove = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), []);
  const push = useCallback(
    (kind: ToastKind, message: string) => {
      const id = Date.now() + Math.random();
      setToasts((t) => [...t.slice(-4), { id, kind, message }]);
      setTimeout(() => remove(id), kind === "error" ? 8000 : 4000);
    },
    [remove],
  );
  const api = useMemo<ToastApi>(
    () => ({
      success: (m) => push("success", m),
      info: (m) => push("info", m),
      error: (m) => push("error", m instanceof Error ? m.message : String(m)),
    }),
    [push],
  );
  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="fixed bottom-4 right-4 z-[60] flex flex-col gap-2 w-[min(24rem,calc(100vw-2rem))]">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={`card flex items-start gap-2 p-3 shadow-xl ${
              t.kind === "error" ? "border-red-700" : t.kind === "success" ? "border-emerald-700" : "border-base-600"
            }`}
          >
            {t.kind === "error" ? (
              <XCircle className="h-5 w-5 text-red-400 shrink-0" />
            ) : t.kind === "success" ? (
              <CheckCircle2 className="h-5 w-5 text-emerald-400 shrink-0" />
            ) : (
              <Info className="h-5 w-5 text-sky-400 shrink-0" />
            )}
            <div className="text-sm text-slate-200 flex-1 whitespace-pre-line">{t.message}</div>
            <button className="text-slate-500 hover:text-slate-300" onClick={() => remove(t.id)} aria-label="Dismiss">
              <X className="h-4 w-4" />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error("useToast outside ToastProvider");
  return ctx;
}

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { Toast as DhToast, type ToastKind } from "../dh/toast";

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
      setTimeout(() => remove(id), kind === "bad" ? 8000 : 4000);
    },
    [remove],
  );
  const api = useMemo<ToastApi>(
    () => ({
      success: (m) => push("good", m),
      info: (m) => push("info", m),
      error: (m) => push("bad", m instanceof Error ? m.message : String(m)),
    }),
    [push],
  );
  return (
    <ToastContext.Provider value={api}>
      {children}
      <div
        className="fixed bottom-4 right-4 z-[60] flex flex-col gap-2 w-[min(26rem,calc(100vw-2rem))] pointer-events-none"
        aria-live="polite"
      >
        {toasts.map((t) => (
          <DhToast key={t.id} kind={t.kind} onDismiss={() => remove(t.id)}>
            {t.message}
          </DhToast>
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

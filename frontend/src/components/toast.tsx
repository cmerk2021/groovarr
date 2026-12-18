import { Toast, toast } from "@heroui/react";
import { createContext, useContext, useMemo, type ReactNode } from "react";

interface ToastApi {
  success: (msg: string) => void;
  error: (msg: unknown) => void;
  info: (msg: string) => void;
}

const api: ToastApi = {
  success: (m) => void toast.success(m, { timeout: 4000 }),
  info: (m) => void toast.info(m, { timeout: 4000 }),
  error: (m) => void toast.danger(m instanceof Error ? m.message : String(m), { timeout: 8000 }),
};

const ToastContext = createContext<ToastApi>(api);

export function ToastProvider({ children }: { children: ReactNode }) {
  const value = useMemo(() => api, []);
  return (
    <ToastContext.Provider value={value}>
      {children}
      <Toast.Provider placement="bottom end" />
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  return useContext(ToastContext);
}

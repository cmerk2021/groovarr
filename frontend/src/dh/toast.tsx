import type { ReactNode } from "react";
import "./toast.css";

export type ToastKind = "good" | "bad" | "info";

/** A single toast. Timing and stacking are handled by ToastProvider. */
export function Toast({ kind = "info", onDismiss, children }: { kind?: ToastKind; onDismiss?: () => void; children: ReactNode }) {
  return (
    <div className="dh-toast" data-kind={kind} role={kind === "bad" ? "alert" : "status"}>
      <span>{children}</span>
      {onDismiss && (
        <button type="button" onClick={onDismiss}>
          Dismiss
        </button>
      )}
    </div>
  );
}

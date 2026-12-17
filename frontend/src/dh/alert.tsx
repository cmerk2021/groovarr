import type { ReactNode } from "react";
import "./alert.css";

export type AlertKind = "good" | "warn" | "bad" | "info";

export function Alert({ kind = "info", title, onDismiss, children }: { kind?: AlertKind; title: ReactNode; onDismiss?: () => void; children?: ReactNode }) {
  return (
    <div className="dh-alert" data-kind={kind} role={kind === "bad" ? "alert" : "status"}>
      <div>
        <strong>{title}</strong>
        {children && <p>{children}</p>}
      </div>
      {onDismiss && (
        <button type="button" aria-label="Dismiss" onClick={onDismiss}>
          <svg viewBox="0 0 12 12" aria-hidden="true">
            <path d="M3 3l6 6M9 3l-6 6" />
          </svg>
        </button>
      )}
    </div>
  );
}

import type { ReactNode } from "react";
import "./status-dot.css";

export type StatusState = "live" | "wait" | "down" | "off";

export function Status({ state = "live", children, title, onClick }: { state?: StatusState; children?: ReactNode; title?: string; onClick?: () => void }) {
  const Tag = onClick ? "button" : "span";
  return (
    <Tag className="dh-status" data-state={state} title={title} onClick={onClick} {...(onClick ? { type: "button" } : {})}>
      {children}
    </Tag>
  );
}

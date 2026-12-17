import type { ReactNode } from "react";
import "./badge.css";
import "./badge-tones.css";

export type BadgeTone = "slate" | "green" | "amber" | "red" | "blue" | "violet" | "teal" | "sky" | "indigo" | "orange" | "zinc";

export function Badge({ tone, children, title, pulse }: { tone?: BadgeTone; children: ReactNode; title?: string; pulse?: boolean }) {
  const className = tone && tone !== "slate" ? "dh-badge dh-badge--" + tone : "dh-badge";
  return (
    <span className={className} title={title}>
      {pulse && <i className="dh-badge-pulse" />}
      {children}
    </span>
  );
}

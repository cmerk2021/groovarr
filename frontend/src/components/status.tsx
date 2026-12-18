import type { ServiceHealth } from "../api";

export type DotState = "live" | "wait" | "down" | "off";

const COLORS: Record<DotState, string> = {
  live: "bg-success",
  wait: "bg-warning",
  down: "bg-danger",
  off: "bg-muted",
};

export function StatusDot({ state, pulse }: { state: DotState; pulse?: boolean }) {
  return (
    <span
      aria-hidden
      className={`inline-block h-2 w-2 rounded-full ${COLORS[state]} ${pulse || state === "wait" ? "pulse-dot" : ""}`}
    />
  );
}

export const HEALTH_DOT: Record<ServiceHealth["status"], DotState> = {
  up: "live",
  down: "down",
  error: "down",
  unconfigured: "off",
  unknown: "wait",
};

import "./spinner.css";

/** Size is the ring's font-size in px (default 16). */
export function Spinner({ label = "Loading", size = 16 }: { label?: string; size?: number }) {
  return <span className="dh-spinner" role="status" aria-label={label} style={{ fontSize: size }} />;
}

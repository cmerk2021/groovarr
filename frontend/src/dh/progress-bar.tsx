import "./progress-bar.css";

/** Without a label the bar renders on its own at full width. */
export function ProgressBar({ label, value, className = "" }: { label?: string; value: number; className?: string }) {
  const percent = Math.max(0, Math.min(100, Math.round(value)));
  return (
    <div className={`dh-progress ${label ? "" : "dh-progress--bare"} ${className}`}>
      {label && (
        <div className="dh-progress-head">
          <span>{label}</span>
          <span>{percent}%</span>
        </div>
      )}
      <div className="dh-progress-track" role="progressbar" aria-label={label ?? "Progress"} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
        <i style={{ width: percent + "%" }} />
      </div>
    </div>
  );
}

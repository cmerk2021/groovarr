import type { ReactNode } from "react";
import "./empty-state.css";

export function EmptyState({ title, text, children }: { title: ReactNode; text?: ReactNode; children?: ReactNode }) {
  return (
    <div className="dh-empty">
      <div className="dh-empty-top" aria-hidden="true" />
      <div className="dh-empty-art" aria-hidden="true">
        <span />
        <span />
        <span>
          <i />
          <b />
          <b />
        </span>
      </div>
      <p className="dh-empty-title">{title}</p>
      {(text || children) && <div className="dh-empty-text">{text ?? children}</div>}
    </div>
  );
}

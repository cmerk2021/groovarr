import { useEffect, useId, useRef, type ReactNode } from "react";
import "./drawer.css";

/** A panel that slides in from the right (a bottom sheet on narrow screens). */
export function Drawer({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode }) {
  const drawer = useRef<HTMLDialogElement>(null);
  const id = useId();

  useEffect(() => {
    const element = drawer.current;
    if (!element) return;
    if (open) {
      element.removeAttribute("data-closing");
      if (!element.open) element.showModal();
      element.querySelector<HTMLElement>("h2")?.focus();
      return;
    }
    if (!element.open) return;
    element.setAttribute("data-closing", "");
    const timer = setTimeout(() => {
      element.removeAttribute("data-closing");
      element.close();
    }, 200);
    return () => clearTimeout(timer);
  }, [open]);

  return (
    <dialog
      className="dh-drawer"
      ref={drawer}
      aria-labelledby={id}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        if (event.target === drawer.current) onClose();
      }}
    >
      <div>
        <button className="dh-drawer-grab" type="button" aria-label="Close" onClick={onClose} />
        <header>
          <h2 id={id} tabIndex={-1}>
            {title}
          </h2>
          <button className="dh-drawer-x" type="button" aria-label="Close" onClick={onClose}>
            <svg viewBox="0 0 12 12" aria-hidden="true">
              <path d="M3 3l6 6M9 3l-6 6" />
            </svg>
          </button>
        </header>
        {open && <div className="dh-drawer-body">{children}</div>}
      </div>
    </dialog>
  );
}

import { useEffect, useId, useRef, type FormEvent, type ReactNode } from "react";
import "./dialog.css";

/**
 * A modal on the dialog element. Without `confirm` it is a plain content
 * window; with it, it gains the cancel / confirm footer.
 */
export function Dialog({
  open,
  onClose,
  title,
  text,
  size,
  danger = false,
  cancel = "Cancel",
  confirm,
  onConfirm,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  text?: ReactNode;
  size?: "small" | "wide";
  danger?: boolean;
  cancel?: string;
  confirm?: string;
  onConfirm?: () => void;
  children?: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const id = useId();

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open) {
      element.removeAttribute("data-closing");
      if (!element.open) element.showModal();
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

  const submit = (event: FormEvent) => {
    event.preventDefault();
    onConfirm?.();
    onClose();
  };

  return (
    <dialog
      className="dh-dialog"
      ref={dialog}
      data-size={size}
      role={danger ? "alertdialog" : undefined}
      aria-labelledby={id + "-title"}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        if (event.target === dialog.current) onClose();
      }}
    >
      <form method="dialog" onSubmit={submit}>
        <header>
          <div style={{ minWidth: 0 }}>
            <h2 id={id + "-title"}>{title}</h2>
            {text && <p>{text}</p>}
          </div>
          <button className="dh-dialog-x" type="button" aria-label="Close" onClick={onClose}>
            <svg viewBox="0 0 12 12" aria-hidden="true">
              <path d="M3 3l6 6M9 3l-6 6" />
            </svg>
          </button>
        </header>
        {open && children != null && <div className="dh-dialog-body">{children}</div>}
        {confirm && (
          <footer>
            <button className="dh-dialog-btn" type="button" onClick={onClose}>
              {cancel}
            </button>
            <button className="dh-dialog-btn" type="submit" data-tone={danger ? "danger" : "primary"}>
              {confirm}
            </button>
          </footer>
        )}
      </form>
    </dialog>
  );
}

"use client";

import { useEffect, useRef } from "react";
import { AlertTriangle, LoaderCircle, X } from "lucide-react";

type Props = {
  open: boolean;
  title: string;
  description: string;
  confirmLabel: string;
  busy?: boolean;
  onCancel: () => void;
  onConfirm: () => void;
};

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel,
  busy = false,
  onCancel,
  onConfirm,
}: Props) {
  const cancelRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const previousOverflow = document.body.style.overflow;
    const shouldLockScroll = previousOverflow !== "hidden";
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) onCancel();
    };
    if (shouldLockScroll) document.body.style.overflow = "hidden";
    window.addEventListener("keydown", closeOnEscape);
    window.requestAnimationFrame(() => cancelRef.current?.focus());
    return () => {
      if (shouldLockScroll) document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", closeOnEscape);
    };
  }, [busy, onCancel, open]);

  if (!open) return null;

  return (
    <div
      className="confirm-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busy) onCancel();
      }}
    >
      <section
        className="confirm-dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-title"
        aria-describedby="confirm-description"
      >
        <div className="confirm-icon"><AlertTriangle size={21} /></div>
        <button
          className="confirm-close"
          onClick={onCancel}
          disabled={busy}
          aria-label="关闭确认框"
        >
          <X size={18} />
        </button>
        <h2 id="confirm-title">{title}</h2>
        <p id="confirm-description">{description}</p>
        <footer>
          <button
            ref={cancelRef}
            className="secondary-button"
            onClick={onCancel}
            disabled={busy}
          >
            取消
          </button>
          <button className="danger-button" onClick={onConfirm} disabled={busy}>
            {busy && <LoaderCircle className="spin" size={16} />}
            {confirmLabel}
          </button>
        </footer>
      </section>
    </div>
  );
}

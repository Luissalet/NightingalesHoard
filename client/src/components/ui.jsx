import React, { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

export function Icon({ d, size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />
    </svg>
  );
}

export function Toast({ message, action, onClose }) {
  useEffect(() => {
    if (!message) return undefined;
    const timer = setTimeout(onClose, action ? 7000 : 4000);
    return () => clearTimeout(timer);
  }, [message, action, onClose]);
  if (!message) return null;
  return (
    <div className="h-toast h-suelto ng-toast" role="status">
      <span className="h-crece">{message}</span>
      {action && <button type="button" className="h-btn h-btn-0 h-btn-s" onClick={() => { onClose(); action.run(); }}>{action.label}</button>}
    </div>
  );
}

/** A dialog over the page: the focus stays inside and goes back to where it was. */
export function Modal({ title, onClose, children, wide }) {
  const box = useRef(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const back = document.activeElement;
    const items = () => [...box.current.querySelectorAll("a[href],button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),summary,[tabindex='0']")].filter((n) => n.offsetParent);
    (items().find((n) => !n.closest(".ng-dialog-head")) || box.current).focus({ preventScroll: true });
    const key = (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close.current(); return; }
      if (e.key !== "Tab") return;
      const all = items(), first = all[0], last = all[all.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last?.focus(); } else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first?.focus(); }
    };
    const node = box.current;
    node.addEventListener("keydown", key);
    return () => { node.removeEventListener("keydown", key); back?.focus?.({ preventScroll: true }); };
  }, []);
  return createPortal(
    <>
      <div className="h-velo" onClick={onClose} />
      <div ref={box} className="h-dialogo h-suelto ng-dialog" data-wide={wide || undefined} role="dialog" aria-modal="true" aria-label={title} tabIndex={-1}>
        <div className="ng-dialog-head"><h2>{title}</h2>
          <button type="button" className="h-btn h-btn-0 h-btn-i h-btn-s" onClick={onClose} aria-label="Cerrar"><Icon d="M6 6l12 12M6 18L18 6" size={14} /></button></div>
        <div className="ng-dialog-body">{children}</div>
      </div>
    </>, document.body);
}

export function Spinner() {
  return <span className="help">…</span>;
}

export function ErrorBanner({ message, onRetry }) {
  if (!message) return null;
  return (
    <div className="h-aviso ng-wrong" role="alert"><span className="h-crece">
      {message}</span>{onRetry && <button type="button" className="h-btn h-btn-0 h-btn-s" onClick={onRetry}>{document.documentElement.lang === "es" ? "Reintentar" : "Retry"}</button>}
    </div>
  );
}

export function EmptyState({ children }) {
  return <div className="ng-empty">{children}</div>;
}

export function Chip({ children, tone }) {
  const cls = tone ? `chip chip-${tone}` : "chip";
  return <span className={cls}>{children}</span>;
}

export function Ask({ title, label, value, save, onSave, onClose, mono }) {
  const [text, setText] = useState(value || "");
  return <Modal title={title} onClose={onClose}>
    <form onSubmit={(e) => { e.preventDefault(); if (text.trim()) { onClose(); if (text !== value) onSave(text.trim()); } }}>
      <input className={`field${mono ? " mono" : ""}`} aria-label={label || title} value={text} onChange={(e) => setText(e.target.value)} onFocus={(e) => e.target.select()} />
      <div className="h-pie"><button type="submit" className="h-btn h-btn-1" disabled={!text.trim()}>{save}</button></div>
    </form></Modal>;
}

/** A phrase in the interface's language, for places without a dictionary key. */
export const Say = ({ es, en }) => (document.documentElement.lang === "es" ? es : en);
export const say = (es, en) => (document.documentElement.lang === "es" ? es : en);

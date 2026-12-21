import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

/** A menu at a point. `items`: `{label, detail?, run, danger?, disabled?}`, `"-"` for a line or `{title}` for a heading. */
export default function Menu({ x, y, items, onClose, label }) {
  const box = useRef(null);
  const [place, setPlace] = useState({ left: x, top: y });
  const back = useRef(document.activeElement);
  useLayoutEffect(() => {
    const b = box.current.getBoundingClientRect();
    setPlace({ left: Math.max(6, Math.min(x, innerWidth - b.width - 6)), top: Math.max(6, Math.min(y, innerHeight - b.height - 6)) });
    box.current.querySelector("button:not(:disabled)")?.focus();
  }, [x, y]);
  useEffect(() => {
    const out = (e) => { if (!box.current?.contains(e.target)) onClose(); };
    addEventListener("pointerdown", out, true);
    return () => removeEventListener("pointerdown", out, true);
  }, [onClose]);
  const close = () => { onClose(); back.current?.focus?.({ preventScroll: true }); };
  function key(e) {
    e.stopPropagation();
    const all = [...box.current.querySelectorAll("button:not(:disabled)")], at = all.indexOf(document.activeElement);
    if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); close(); }
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); all[(at + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length]?.focus(); }
  }
  return createPortal(
    <div ref={box} className="h-menu h-suelto" role="menu" aria-label={label} style={place} onKeyDown={key}>
      {items.filter(Boolean).map((item, i) => item === "-" ? <hr key={i} /> : item.title ? <div key={i} className="ng-menu-title">{item.title}</div> : (
        <button key={i} type="button" className="h-fila" role="menuitem" disabled={item.disabled} data-danger={item.danger || undefined} onClick={() => { close(); item.run(); }}>
          <span className="h-crece">{item.label}</span>{item.detail && <small>{item.detail}</small>}
        </button>
      ))}
    </div>, document.body);
}

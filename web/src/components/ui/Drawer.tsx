import { useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Question } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import { Icon } from "./Icon";
import { isImeComposing, trapTabKey, useRestoreFocus } from "./keyboard";

/** A panel at the right edge of the settings window, or of the page: explanations, a history, one thing up close. */
export function Drawer({ title, head, onClose, children, footer, className = "" }: {
  title: string;
  /** Stands in the place of the title, which then only names the panel. */
  head?: ReactNode;
  onClose: () => void; children: ReactNode; footer?: ReactNode; className?: string;
}) {
  const tr = useT();
  const box = useRef<HTMLElement>(null);
  useRestoreFocus();
  const host = document.querySelector(".settings-layout") ?? document.body;
  return createPortal(<div className="drawer-backdrop"
    onPointerDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <section ref={box} className={`drawer${className ? ` ${className}` : ""}`} role="dialog" aria-modal="true" aria-label={title}
      onKeyDown={(event) => {
        if (isImeComposing(event)) return;
        trapTabKey(box.current, event);
        if (event.key !== "Escape" || event.defaultPrevented) return;
        event.preventDefault();
        event.stopPropagation();
        onClose();
      }}>
      <header className="drawer-head">
        {head ?? <h2>{title}</h2>}
        <button type="button" className="icon-button" autoFocus aria-label={tr("web.close")} onClick={onClose}><Icon name="x" size={16} /></button>
      </header>
      <div className="drawer-body">{children}</div>
      {footer && <footer className="drawer-foot">{footer}</footer>}
    </section>
  </div>, host);
}

/** The "?" beside a heading; it opens the explanation. */
export function HelpButton({ label, onClick }: { label: string; onClick: () => void }) {
  return <button type="button" className="icon-button help-button" aria-label={label} data-tip={label} onClick={onClick}>
    <Question size={16} aria-hidden="true" />
  </button>;
}

/** A "?" whose whole explanation fits in its tooltip. */
export function HelpTip({ text }: { text: string }) {
  return <button type="button" className="icon-button help-button" aria-label={text} data-tip={text} data-tip-click="">
    <Question size={16} aria-hidden="true" />
  </button>;
}

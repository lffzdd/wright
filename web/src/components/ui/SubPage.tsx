import { Fragment, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ArrowLeft } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import { isImeComposing } from "./keyboard";

/** Which item of a settings list is open. The list stays as it was behind it, for coming back to the same place. */
export function useSubPage<T>() {
  const ref = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState<T | null>(null);
  const before = useRef<{ top: number; focus: Element | null }>({ top: 0, focus: null });
  const go = (next: T) => {
    if (!open) before.current = { top: ref.current?.closest(".set-body")?.scrollTop ?? 0, focus: document.activeElement };
    setOpen(next);
  };
  useLayoutEffect(() => {
    const box = ref.current?.closest(".set-body");
    if (box) box.scrollTop = open ? 0 : before.current.top;
    if (!open && before.current.focus instanceof HTMLElement) before.current.focus.focus({ preventScroll: true });
  }, [open]);
  return { ref, open, go, back: () => setOpen(null) };
}

/** One item on a page of its own, with the way back; Escape goes back too. */
export function SubPage({ trail, name, actions, children }: {
  /** The pages above this one, outermost first. */
  trail: Array<{ label: string; onClick: () => void }>;
  name: string; actions?: ReactNode; children: ReactNode;
}) {
  const tr = useT();
  const above = trail[trail.length - 1];
  return <div className="sub-page" onKeyDown={(event) => {
    if (isImeComposing(event) || event.key !== "Escape" || event.defaultPrevented) return;
    event.preventDefault();
    event.stopPropagation();
    above.onClick();
  }}>
    <div className="sub-crumb">
      <button type="button" className="icon-button" autoFocus aria-label={tr("web.back_to", { name: above.label })}
        onClick={above.onClick}><ArrowLeft size={15} /></button>
      {trail.map(({ label, onClick }) => <Fragment key={label}>
        <button type="button" className="text-button" onClick={onClick}>{label}</button><span aria-hidden="true">/</span>
      </Fragment>)}
      <b>{name}</b>
      <div className="sub-crumb-actions">{actions}</div>
    </div>
    {children}
  </div>;
}

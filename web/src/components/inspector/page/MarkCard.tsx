import { X } from "@phosphor-icons/react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { formatShortcut } from "../../../app/shortcuts";
import { useT } from "../../../i18n";
import type { Box, Picked } from "../../../picker/protocol";
import { isImeComposing } from "../../ui/keyboard";
import { labelOfPicked } from "./pageMark";

const GAP = 8;

/** What to do with the part of the page that is picked, written right beside it. */
export function MarkCard({ picked, box, saving, onSave, onCancel }: {
  picked: Picked; box: Box; saving: boolean; onSave: (note: string, send: boolean) => void; onCancel: () => void;
}) {
  const tr = useT();
  const card = useRef<HTMLFormElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const [note, setNote] = useState("");
  useEffect(() => { input.current?.focus({ preventScroll: true }); }, [picked]);
  useLayoutEffect(() => {
    const node = card.current;
    const view = node?.parentElement;
    if (!node || !view) return;
    const within = (value: number, size: number, room: number) => Math.max(GAP, Math.min(value, room - size - GAP));
    const below = box.y + box.height + GAP;
    const above = box.y - node.offsetHeight - GAP;
    const fits = below + node.offsetHeight + GAP <= view.clientHeight || above < GAP;
    node.style.left = `${within(box.x, node.offsetWidth, view.clientWidth)}px`;
    node.style.top = `${within(fits ? below : above, node.offsetHeight, view.clientHeight)}px`;
  }, [box, picked]);
  const label = [picked.area && tr("web.page.area"), labelOfPicked(picked)].filter(Boolean).join(" · ");
  const sendKeys = formatShortcut("Mod+Enter", true);
  return <form ref={card} className="mark-card" aria-label={tr("web.page.note")} aria-busy={saving}
    onSubmit={(event) => { event.preventDefault(); onSave(note, false); }}
    onKeyDown={(event) => {
      if (event.key !== "Escape" || isImeComposing(event)) return;
      event.preventDefault();
      event.stopPropagation();
      onCancel();
    }}>
    <div className="mark-card-head">
      <span className="mono" title={label}>{label}</span>
      <button type="button" className="icon-button" aria-label={tr("web.page.drop")} onClick={onCancel}><X size={13} /></button>
    </div>
    <textarea ref={input} rows={2} value={note} readOnly={saving} aria-label={tr("web.page.note")}
      placeholder={tr("web.page.note_placeholder")} onChange={(event) => setNote(event.target.value)}
      onKeyDown={(event) => {
        if (event.key !== "Enter" || event.shiftKey || isImeComposing(event)) return;
        event.preventDefault();
        onSave(note, event.metaKey || event.ctrlKey);
      }} />
    <div className="mark-card-actions">
      <button type="button" className="button ghost sm" disabled={saving} data-tip={sendKeys}
        onClick={() => onSave(note, true)}>{tr("web.page.send_now")}</button>
      <button type="submit" className="button primary sm" disabled={saving} data-tip="↵">
        {tr(saving ? "web.page.adding" : "web.page.add")}</button>
    </div>
  </form>;
}

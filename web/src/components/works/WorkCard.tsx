import { Sparkle } from "@phosphor-icons/react";
import { useState } from "react";
import { useT } from "../../i18n";
import type { Work, WorkPatch } from "../../types";
import { useDraftText } from "./useDraftText";
import { WORK_COLORS, WORK_ICONS, WorkIcon } from "./WorkIcon";

type Edit = { work: Work; save: (values: WorkPatch) => void };

/** Its picture, name and purpose, changed right where they stand. */
export function WorkCard({ work, save }: Edit) {
  const tr = useT();
  const [picking, setPicking] = useState(false);
  const name = useDraftText(work.name, (text) => save({ name: text }), true);
  const description = useDraftText(work.description, (text) => save({ description: text }));
  return <div className="work-card">
    <div className="work-card-top">
      <button type="button" className="work-look" aria-expanded={picking} aria-label={tr("web.work.look")}
        data-tip={tr("web.work.look")} onClick={() => setPicking(!picking)}><WorkIcon work={work} size="large" /></button>
      <div className="work-words">
        <input {...name} className="work-name" aria-label={tr("web.work.name")} maxLength={40}
          onFocus={(event) => event.target.select()} />
        <input {...description} className="work-purpose" aria-label={tr("web.work.description")}
          placeholder={tr("web.work.description")} maxLength={300} />
      </div>
    </div>
    {picking && <div className="work-looks">
      <div className="work-colors">{WORK_COLORS.map((color) => <button key={color} type="button" data-color={color}
        className="work-icon" aria-label={color} aria-pressed={color === work.color} onClick={() => save({ color })} />)}</div>
      <div className="work-pictures">{Object.entries(WORK_ICONS).map(([icon, Shown]) => <button key={icon} type="button"
        className="icon-button" aria-label={icon} aria-pressed={icon === work.icon} onClick={() => save({ icon })}>
        <Shown size={17} /></button>)}</div>
    </div>}
  </div>;
}

/** The longest text that a draft is made from. */
const MAX_WISH = 4_000;

/** What an empty one is to do, from which the rest can be put together. It is kept as the instructions. */
export function WishBox({ work, save, drafting, onDraft }: Edit & {
  drafting: boolean;
  onDraft: (wish: string) => void;
}) {
  const tr = useT();
  const text = useDraftText(work.instructions, (instructions) => save({ instructions }));
  const wish = text.value.trim();
  return <div className="work-instructions">
    <label>
      <span>{tr("web.block.instructions")}</span>
      <textarea {...text} rows={4} maxLength={20_000} readOnly={drafting} autoFocus={!work.instructions}
        placeholder={tr("web.work.wish_hint")} />
    </label>
    <div className="work-wish"><p className="hint" role="status">
      {tr(drafting ? "web.work.drafting" : "web.work.wish_help")}</p>
    <button type="button" className="button primary" disabled={!wish || wish.length > MAX_WISH || drafting}
      onClick={() => onDraft(wish)}>
      {drafting ? <span className="spin" aria-hidden="true" /> : <Sparkle size={14} />}{tr("web.work.draft")}</button>
    </div>
  </div>;
}

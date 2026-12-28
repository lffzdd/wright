import { Plus, Sparkle, X } from "@phosphor-icons/react";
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

/** The instructions as a brick across the whole plate: they tell one work from another more than anything else. */
export function InstructionsBrick({ work, save, drafting, onDraft }: Edit & {
  drafting: boolean;
  /** Puts the rest together from what is written here; missing once there is something to lose. */
  onDraft?: (wish: string) => void;
}) {
  const tr = useT();
  const text = useDraftText(work.instructions, (instructions) => save({ instructions }));
  const wish = text.value.trim();
  return <div className="work-instructions">
    <label>
      <span>{tr("web.block.instructions")}</span>
      <textarea {...text} rows={4} maxLength={20_000} readOnly={drafting}
        autoFocus={Boolean(onDraft) && !work.instructions} placeholder={tr(onDraft ? "web.work.wish_hint" : "web.work.instructions_hint")} />
    </label>
    {onDraft && <div className="work-wish"><p className="hint" role="status">
      {tr(drafting ? "web.work.drafting" : "web.work.wish_help")}</p>
    <button type="button" className="button primary" disabled={!wish || wish.length > MAX_WISH || drafting}
      onClick={() => onDraft(wish)}>
      {drafting ? <span className="spin" aria-hidden="true" /> : <Sparkle size={14} />}{tr("web.work.draft")}</button>
    </div>}
  </div>;
}

const MOST = 6;

/** The sentences on the front page that begin a conversation. */
export function StartersEditor({ work, save }: Edit) {
  const tr = useT();
  const [rows, setRows] = useState(work.starters);
  const change = (next: Work["starters"]) => {
    setRows(next);
    // One that is half written waits for its other half.
    const whole = next.filter(({ title, prompt }) => title.trim() && prompt.trim());
    if (JSON.stringify(whole) !== JSON.stringify(work.starters)) save({ starters: whole });
  };
  const edit = (index: number, values: Partial<Work["starters"][number]>) => change(
    rows.map((row, at) => at === index ? { ...row, ...values } : row));
  return <section className="work-starters">
    <h2 className="blocks-loose">{tr("web.work.starters")}</h2>
    <p className="hint">{tr("web.work.starters_hint")}</p>
    {rows.map((row, index) => <StarterRow key={`${index}-${rows.length}`} row={row} onChange={(values) => edit(index, values)}
      onRemove={() => change(rows.filter((_, at) => at !== index))} />)}
    {rows.length < MOST && <button type="button" className="text-button work-add"
      onClick={() => setRows([...rows, { title: "", prompt: "" }])}><Plus size={13} />{tr("web.work.starter_add")}</button>}
  </section>;
}

function StarterRow({ row, onChange, onRemove }: {
  row: Work["starters"][number]; onChange: (values: Partial<Work["starters"][number]>) => void; onRemove: () => void;
}) {
  const tr = useT();
  const title = useDraftText(row.title, (text) => onChange({ title: text }));
  const prompt = useDraftText(row.prompt, (text) => onChange({ prompt: text }));
  return <div className="work-starter">
    <input {...title} aria-label={tr("web.work.starter_title")} placeholder={tr("web.work.starter_title")}
      maxLength={80} autoFocus={!row.title && !row.prompt} />
    <input {...prompt} aria-label={tr("web.work.starter_prompt")} placeholder={tr("web.work.starter_prompt")} maxLength={4_000} />
    <button type="button" className="icon-button" aria-label={tr("web.work.starter_remove")}
      data-tip={tr("web.work.starter_remove")} onClick={onRemove}><X size={13} /></button>
  </div>;
}

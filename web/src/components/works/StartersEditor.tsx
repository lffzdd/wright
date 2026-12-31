import { CaretUp, ChatText, Plus, X } from "@phosphor-icons/react";
import { useState } from "react";
import { useT } from "../../i18n";
import type { Work, WorkPatch } from "../../types";
import { HelpTip } from "../ui/Drawer";

type Starter = Work["starters"][number];
const MOST = 6;
const SHORT = 24;

/** What stands on the button of a starter without words of its own: how it begins. */
export function shortOf(prompt: string): string {
  const [first] = prompt.trim().split(/[\n。！？；!?;]|[.,，：:](?=\s|$)/);
  return first.length > SHORT ? `${first.slice(0, SHORT).trimEnd()}…` : first;
}

/** The sentences on the front page that begin a conversation: a card each, which opens in place. */
export function StartersEditor({ work, save }: { work: Work; save: (values: WorkPatch) => void }) {
  const tr = useT();
  const [rows, setRows] = useState(() => work.starters.map(
    ({ title, prompt }) => ({ title: title === shortOf(prompt) ? "" : title, prompt })));
  const [open, setOpen] = useState<number | null>(null);
  const change = (next: Starter[]) => {
    setRows(next);
    // One without anything to say waits for it.
    const whole = next.filter(({ prompt }) => prompt.trim())
      .map(({ title, prompt }) => ({ title: title.trim() || shortOf(prompt), prompt }));
    if (JSON.stringify(whole) !== JSON.stringify(work.starters)) save({ starters: whole });
  };
  const close = () => {
    setOpen(null);
    setRows((now) => now.filter(({ title, prompt }) => title.trim() || prompt.trim()));
  };
  return <section className="work-starters">
    <h2 className="blocks-loose">{tr("web.work.starters")}<HelpTip text={tr("web.work.starters_hint")} /></h2>
    <div className="starter-cards">
      {rows.map((row, index) => open === index
        ? <StarterForm key={index} row={row} onClose={close}
            onChange={(values) => change(rows.map((other, at) => at === index ? { ...other, ...values } : other))}
            onRemove={() => { change(rows.filter((_, at) => at !== index)); setOpen(null); }} />
        : <button type="button" key={index} className="starter-card" data-tip={row.prompt || undefined}
            aria-expanded={false} onClick={() => setOpen(index)}>
            <ChatText size={14} aria-hidden="true" /><span>{row.title || shortOf(row.prompt)}</span></button>)}
      {rows.length < MOST && <button type="button" className="starter-card new" onClick={() => {
        const kept = rows.filter(({ title, prompt }) => title.trim() || prompt.trim());
        setRows([...kept, { title: "", prompt: "" }]);
        setOpen(kept.length);
      }}><Plus size={13} aria-hidden="true" /><span>{tr("web.work.starter_add")}</span></button>}
    </div>
  </section>;
}

function StarterForm({ row, onChange, onRemove, onClose }: {
  row: Starter; onChange: (values: Partial<Starter>) => void; onRemove: () => void; onClose: () => void;
}) {
  const tr = useT();
  return <div className="starter-form" role="group" aria-label={row.title || shortOf(row.prompt) || tr("web.work.starter_add")}
    onKeyDown={(event) => { if (event.key === "Escape") { event.stopPropagation(); onClose(); } }}>
    <textarea value={row.prompt} rows={2} maxLength={4_000} autoFocus aria-label={tr("web.work.starter_prompt")}
      placeholder={tr("web.work.starter_prompt")} onChange={(event) => onChange({ prompt: event.target.value })} />
    <div>
      <input value={row.title} maxLength={80} aria-label={tr("web.work.starter_title")}
        placeholder={shortOf(row.prompt) || tr("web.work.starter_title")}
        onChange={(event) => onChange({ title: event.target.value })} />
      <button type="button" className="icon-button" aria-label={tr("web.work.starter_remove")}
        data-tip={tr("web.work.starter_remove")} onClick={onRemove}><X size={13} /></button>
      <button type="button" className="icon-button" aria-label={tr("web.work.starter_done")}
        data-tip={tr("web.work.starter_done")} onClick={onClose}><CaretUp size={13} /></button>
    </div>
  </div>;
}

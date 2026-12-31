import { useState } from "react";
import { useT } from "../../../i18n";
import { Icon } from "../../ui/Icon";
import { isImeComposing } from "../../ui/keyboard";
import { useDraft } from "./useDraft";

/** Sentences, one to a line. The empty line at the end takes the next one. */
export function SentenceList({ label, example, stored, disabled, apply }: {
  label: string; example: string; stored: readonly string[]; disabled: boolean;
  apply: (value: string[] | null) => void;
}) {
  const tr = useT();
  const [next, setNext] = useState("");
  const save = (entries: string[]) => apply(entries.length ? entries : null);
  const add = () => {
    const text = next.trim();
    setNext("");
    if (text && !stored.includes(text)) save([...stored, text]);
  };
  const change = (index: number, text: string) => (
    save(stored.flatMap((entry, at) => { if (at !== index) return [entry]; return text ? [text] : []; })));
  return <div className="sentences" role="group" aria-label={label}>
    {stored.map((entry, index) => <div key={entry} className="sentence">
      <Sentence label={`${label} ${index + 1}`} saved={entry} disabled={disabled} onSave={(text) => change(index, text)} />
      <button type="button" className="icon-button entry-remove" disabled={disabled}
        aria-label={tr("web.entries.remove", { row: index + 1 })} onClick={() => change(index, "")}>
        <Icon name="x" size={12} /></button>
    </div>)}
    {!disabled && <input aria-label={tr("web.entries.add_to", { name: label })} value={next} spellCheck={false}
      placeholder={tr("web.entries.example", { example })} onChange={(event) => setNext(event.target.value)} onBlur={add}
      onKeyDown={(event) => {
        if (isImeComposing(event)) return;
        if (event.key === "Enter") { event.preventDefault(); add(); }
        if (event.key === "Escape" && next) { event.preventDefault(); event.stopPropagation(); setNext(""); }
      }} />}
  </div>;
}

function Sentence({ label, saved, disabled, onSave }: {
  label: string; saved: string; disabled: boolean; onSave: (text: string) => void;
}) {
  const [draft, setDraft] = useDraft(saved);
  const commit = () => { if (draft.trim() !== saved) onSave(draft.trim()); };
  return <input aria-label={label} value={draft} disabled={disabled} spellCheck={false}
    onChange={(event) => setDraft(event.target.value)} onBlur={commit}
    onKeyDown={(event) => {
      if (isImeComposing(event)) return;
      if (event.key === "Enter") { event.preventDefault(); commit(); }
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); setDraft(saved); }
    }} />;
}

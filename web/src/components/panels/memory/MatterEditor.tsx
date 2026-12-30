import { useState } from "react";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import { isImeComposing } from "../../ui/keyboard";
import type { Matter, RunAction } from "./types";

const FIELDS = ["title", "progress", "next_step"] as const;

/** What a matter is, how far it is and what is left, edited where it stands. */
export function MatterEditor({ projectId, matter, run, onClose }: {
  projectId: string; matter: Matter; run: RunAction; onClose: () => void;
}) {
  const tr = useT();
  const { title, progress, next_step } = matter;
  const [draft, setDraft] = useState({ title, progress, next_step });
  const change = (name: typeof FIELDS[number]) => (event: { target: { value: string } }) => (
    setDraft({ ...draft, [name]: event.target.value })
  );
  const save = async () => {
    if (!draft.title.trim()) return;
    const changed = FIELDS.filter((name) => draft[name] !== matter[name]).map((name) => [name, draft[name]]);
    if (!changed.length) { onClose(); return; }
    const body = { ...Object.fromEntries(changed), expected_revision: matter.revision };
    if (await run(() => api.updateMatter(projectId, matter.id, body))) onClose();
  };
  return <div className="mem-edit" onKeyDown={(event) => {
    if (isImeComposing(event)) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      onClose();
    } else if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
      event.preventDefault();
      void save();
    }
  }}>
    {FIELDS.map((name) => <label key={name} className="mem-field">
      <span>{tr(`web.memory.field.${name}`)}</span>
      {name === "title"
        ? <input value={draft.title} autoFocus onChange={change(name)} />
        : <textarea rows={2} value={draft[name]} onChange={change(name)} />}
    </label>)}
    <div className="mem-edit-actions">
      <button type="button" className="button" onClick={onClose}>{tr("web.cancel")}</button>
      <button type="button" className="button primary" disabled={!draft.title.trim()} onClick={() => { void save(); }}>{tr("web.panel.save")}</button>
    </div>
  </div>;
}

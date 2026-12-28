import { useState } from "react";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import { isImeComposing } from "../../ui/keyboard";
import { Select } from "../../ui/Select";
import { KindPicker } from "./KindPicker";
import type { FactKind, RunAction, Space } from "./types";

const NEW_SPACE = "__new__";

/** Who a new fact is about, from the space it goes into. */
const SUBJECTS: Record<string, "user" | "project"> = { global: "user", current: "project" };

export function FactComposer({ projectId, spaces, run, onClose }: {
  projectId: string; spaces: Space[]; run: RunAction; onClose: () => void;
}) {
  const tr = useT();
  const [content, setContent] = useState("");
  const [kind, setKind] = useState<FactKind>("fact");
  const [space, setSpace] = useState("current");
  const [personal, setPersonal] = useState("");
  const [pin, setPin] = useState(false);
  const personalSpaces = spaces.filter((item) => item.type === "personal");
  const target = space === NEW_SPACE ? personal.trim() : space;
  const ready = Boolean(content.trim()) && Boolean(target);

  const submit = async () => {
    if (!ready) return;
    const subject = SUBJECTS[target] ?? "other";
    if (await run(() => api.createFact(projectId, { content, kind, space: target, subject, pin }))) onClose();
  };

  return <form className="mem-composer" onSubmit={(event) => { event.preventDefault(); submit().catch(() => undefined); }}
    onKeyDown={(event) => {
      if (isImeComposing(event) || event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      onClose();
    }}>
    <textarea aria-label={tr("web.memory.fact.content")} placeholder={tr("web.memory.composer.placeholder")} value={content} rows={3} autoFocus
      onChange={(event) => setContent(event.target.value)}
      onKeyDown={(event) => {
        if (isImeComposing(event)) return;
        if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) { event.preventDefault(); submit().catch(() => undefined); }
      }} />
    <div className="mem-composer-row">
      <span className="mem-composer-label">{tr("web.memory.fact.kind")}</span>
      <KindPicker value={kind} onChange={setKind} />
    </div>
    <div className="mem-composer-row">
      <span className="mem-composer-label">{tr("web.memory.composer.where")}</span>
      <Select className="field-select mem-composer-space" ariaLabel={tr("web.memory.composer.where")} value={space} onChange={setSpace}
        options={[
          { value: "current", label: tr("web.memory.space.project_long") },
          { value: "global", label: tr("web.memory.space.global_long") },
          ...personalSpaces.map((item) => ({ value: item.id, label: item.name })),
          { value: NEW_SPACE, label: tr("web.memory.space.new_personal") },
        ]} />
      {space === NEW_SPACE && <input aria-label={tr("web.memory.space.personal_name")} placeholder={tr("web.memory.space.personal_name")} value={personal}
        onChange={(event) => setPersonal(event.target.value)} className="mem-composer-personal" />}
    </div>
    <div className="mem-composer-foot">
      <label className="mem-check">
        <input type="checkbox" checked={pin} onChange={(event) => setPin(event.target.checked)} />
        <span>{tr("web.memory.composer.pin")}</span>
      </label>
      <span className="mem-dim mem-kbd">{tr("web.memory.composer.shortcut")}</span>
      <button type="button" className="button" onClick={onClose}>{tr("web.cancel")}</button>
      <button type="submit" className="button primary" disabled={!ready}>{tr("web.memory.composer.save")}</button>
    </div>
  </form>;
}

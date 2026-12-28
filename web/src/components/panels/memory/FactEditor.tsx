import { useState } from "react";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import { isImeComposing } from "../../ui/keyboard";
import { KindPicker } from "./KindPicker";
import type { Fact, RunAction } from "./types";

/** The words, kind and reason of a fact, edited where it stands. */
export function FactEditor({ projectId, fact, run, onClose }: {
  projectId: string; fact: Fact; run: RunAction; onClose: () => void;
}) {
  const tr = useT();
  const [content, setContent] = useState(fact.content);
  const [why, setWhy] = useState(fact.why);
  const [kind, setKind] = useState(fact.kind);
  const save = async () => {
    if (!content.trim()) return;
    const changed: Record<string, unknown> = {};
    if (content !== fact.content) changed.content = content;
    if (why !== fact.why) changed.why = why;
    if (kind !== fact.kind) changed.kind = kind;
    if (!Object.keys(changed).length) { onClose(); return; }
    changed.expected_revision = fact.revision;
    if (await run(() => api.updateFact(projectId, fact.id, changed))) onClose();
  };
  return <div className="mem-edit" onKeyDown={(event) => {
    if (isImeComposing(event) || event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    onClose();
  }}>
    <textarea aria-label={tr("web.memory.fact.content")} value={content} rows={3} autoFocus
      onChange={(event) => setContent(event.target.value)}
      onKeyDown={(event) => {
        if (isImeComposing(event) || event.key !== "Enter" || !(event.metaKey || event.ctrlKey)) return;
        event.preventDefault();
        void save();
      }} />
    <KindPicker value={kind} onChange={setKind} />
    <input aria-label={tr("web.memory.fact.why")} placeholder={tr("web.memory.fact.why_placeholder")} value={why}
      onChange={(event) => setWhy(event.target.value)} />
    <div className="mem-edit-actions">
      <button type="button" className="button" onClick={onClose}>{tr("web.cancel")}</button>
      <button type="button" className="button primary" disabled={!content.trim()} onClick={() => { void save(); }}>{tr("web.panel.save")}</button>
    </div>
  </div>;
}

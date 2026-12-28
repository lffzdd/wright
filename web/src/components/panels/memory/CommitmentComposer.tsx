import { useState } from "react";
import { CalendarBlank } from "@phosphor-icons/react";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import { isImeComposing } from "../../ui/keyboard";
import type { RunAction } from "./types";

export function CommitmentComposer({ projectId, run, onClose }: {
  projectId: string; run: RunAction; onClose: () => void;
}) {
  const tr = useT();
  const [content, setContent] = useState("");
  const [due, setDue] = useState("");
  const submit = async () => {
    if (!content.trim()) return;
    if (await run(() => api.createCommitment(projectId, { content, due }))) onClose();
  };
  return <form className="mem-composer" onSubmit={(event) => { event.preventDefault(); submit().catch(() => undefined); }}
    onKeyDown={(event) => {
      if (isImeComposing(event) || event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      onClose();
    }}>
    <input aria-label={tr("web.memory.commitment.content")} placeholder={tr("web.memory.commitment.placeholder")} value={content} autoFocus
      onChange={(event) => setContent(event.target.value)}
      onKeyDown={(event) => { if (isImeComposing(event) && event.key === "Enter") event.preventDefault(); }} />
    <div className="mem-composer-foot">
      <label className="mem-date">
        <CalendarBlank size={14} aria-hidden="true" />
        <input type="date" aria-label={tr("web.memory.commitment.due")} value={due} onChange={(event) => setDue(event.target.value)} />
      </label>
      <span className="mem-dim">{tr("web.memory.commitment.due_hint")}</span>
      <button type="button" className="button" onClick={onClose}>{tr("web.cancel")}</button>
      <button type="submit" className="button primary" disabled={!content.trim()}>{tr("web.memory.commitment.add")}</button>
    </div>
  </form>;
}

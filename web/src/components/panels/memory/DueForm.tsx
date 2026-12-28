import { useState } from "react";
import { useT } from "../../../i18n";
import { isImeComposing } from "../../ui/keyboard";
import { updateCommitment } from "./commitmentActions";
import type { Commitment, RunAction } from "./types";

/** Changes or removes the day a commitment is due. */
export function DueForm({ projectId, item, run, onClose }: {
  projectId: string; item: Commitment; run: RunAction; onClose: () => void;
}) {
  const tr = useT();
  const [due, setDue] = useState(item.due.slice(0, 10));
  const save = async (value: string) => {
    if (await updateCommitment(projectId, item, { due: value }, run)) onClose();
  };
  return <div className="mem-inline-form" onKeyDown={(event) => {
    if (isImeComposing(event) || event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    onClose();
  }}>
    <input type="date" aria-label={tr("web.memory.commitment.due")} value={due} onChange={(event) => setDue(event.target.value)} autoFocus />
    <button type="button" className="button" onClick={onClose}>{tr("web.cancel")}</button>
    <button type="button" className="button" onClick={() => { void save(""); }}>{tr("web.memory.commitment.clear_due")}</button>
    <button type="button" className="button primary" disabled={!due} onClick={() => { void save(due); }}>{tr("web.panel.save")}</button>
  </div>;
}

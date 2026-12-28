import type { ReactNode } from "react";
import { ArrowLeft } from "@phosphor-icons/react";
import { useT } from "../../../i18n";
import { isImeComposing } from "../../ui/keyboard";
import { ChangeItem } from "./ChangeItem";
import { useItemChanges } from "./useMemory";
import type { MemoryKind, RunAction } from "./types";

/** One memory on a page of its own: the way back, what it says, and what happened to it. */
export function DetailPage({ kind, id, projectId, data, run, actions, onBack, children }: {
  kind: MemoryKind; id: string; projectId: string;
  /** Read the changes again when this changes. */
  data: unknown;
  run: RunAction; actions: ReactNode; onBack: () => void; children: ReactNode;
}) {
  const tr = useT();
  const changes = useItemChanges(projectId, id, data);
  return <div className="mem-page" onKeyDown={(event) => {
    if (isImeComposing(event) || event.key !== "Escape" || event.defaultPrevented) return;
    event.preventDefault();
    event.stopPropagation();
    onBack();
  }}>
    <div className="mem-crumb">
      <button type="button" className="icon-button" autoFocus aria-label={tr("web.memory.back")} onClick={onBack}><ArrowLeft size={15} /></button>
      <button type="button" className="text-button" onClick={onBack}>{tr(`web.memory.tab.${kind}`)}</button>
      <span className="mem-dim">/</span><b>{tr("web.memory.detail")}</b>
      <div className="mem-crumb-actions">{actions}</div>
    </div>
    {children}
    {changes.length > 0 && <section className="mem-group">
      <header className="mem-group-head"><h3>{tr("web.memory.detail.changes")}</h3></header>
      <ol className="mem-changes">{changes.map((change) => <ChangeItem key={change.id} projectId={projectId} change={change} run={run} />)}</ol>
    </section>}
  </div>;
}

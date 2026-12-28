import type { ReactNode } from "react";
import { useT } from "../../../i18n";
import { SubPage } from "../../ui/SubPage";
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
  return <SubPage trail={[{ label: tr(`web.memory.tab.${kind}`), onClick: onBack }]} name={tr("web.memory.detail")} actions={actions}>
    {children}
    {changes.length > 0 && <section className="mem-group">
      <header className="mem-group-head"><h3>{tr("web.memory.detail.changes")}</h3></header>
      <ol className="mem-changes">{changes.map((change) => <ChangeItem key={change.id} projectId={projectId} change={change} run={run} />)}</ol>
    </section>}
  </SubPage>;
}

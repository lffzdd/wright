import { useState } from "react";
import { droppedFiles } from "../../../app/droppedFiles";
import { useT } from "../../../i18n";
import type { KnowledgeStatusView, KnowledgeWhere } from "../../../types";
import { confirmDialog } from "../../ui/dialogs";
import { HelpTip } from "../../ui/Drawer";
import { Icon } from "../../ui/Icon";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { KnowledgeSourceRow } from "./KnowledgeSourceRow";
import { removeSource } from "./removeSource";
import { useAddKnowledge } from "./useAddKnowledge";
import type { Knowledge } from "./useKnowledge";

/** The files, folders and pages of this project, or of all projects, and adding more. */
export function KnowledgeSources({ knowledge, status, onOpen }: {
  knowledge: Knowledge; status: KnowledgeStatusView; onOpen: (where: KnowledgeWhere, id: string) => void;
}) {
  const tr = useT();
  const [chosen, setChosen] = useState<KnowledgeWhere>("project");
  const [dragging, setDragging] = useState(false);
  const where = status.project ? chosen : "everywhere";
  const { sources, job, truncated } = status[where] ?? status.everywhere;
  const adding = Boolean(knowledge.adding);
  const { choices, menu, parts } = useAddKnowledge(knowledge, where);

  const rebuild = async () => {
    const message = tr(status.search === "hybrid" ? "web.knowledge.rebuild_vectors" : "web.knowledge.rebuild_hint");
    if (await confirmDialog({ title: tr("web.knowledge.rebuild"), message, confirmLabel: tr("web.knowledge.rebuild") })) await knowledge.rebuild();
  };
  const progress = () => {
    if (adding) return tr("web.knowledge.adding", { name: knowledge.adding });
    if (job.running) return job.total ? tr("web.knowledge.indexing", { done: job.done, total: job.total }) : tr("web.knowledge.checking");
    if (job.error) return tr("web.knowledge.index_failed", { error: job.error });
    if (truncated) return tr("web.knowledge.truncated");
    return sources.length ? tr("web.knowledge.drop_more") : "";
  };

  return <section className={`knowledge-sources${dragging ? " drag" : ""}`}
    onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
    onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node)) setDragging(false); }}
    onDrop={(event) => {
      event.preventDefault();
      setDragging(false);
      if (!adding) void droppedFiles(event.dataTransfer).then((files) => knowledge.upload(where, files));
    }}>
    <div className="knowledge-head">
      <h3>{tr("web.knowledge.sources")}</h3><HelpTip text={tr(`web.knowledge.where_${where}_hint`)} /><span className="spacer" />
      {status.project && <SegmentedControl<KnowledgeWhere> ariaLabel={tr("web.knowledge.where")} value={where} onChange={setChosen}
        options={[{ value: "project", label: tr("web.knowledge.where_project") }, { value: "everywhere", label: tr("web.knowledge.where_everywhere") }]} />}
      {menu}
    </div>
    {parts}
    <div className="knowledge-list">
      {sources.length > 0 && <ul>{sources.map((source) => <KnowledgeSourceRow key={source.id}
        source={source} busy={adding}
        onOpen={() => onOpen(where, source.id)}
        onRetry={() => { void (source.url ? knowledge.add(where, { url: source.url }) : knowledge.reload()); }}
        onRemove={() => { void removeSource(tr, knowledge, where, source); }} />)}</ul>}
      {!sources.length && <div className="knowledge-drop">
        <Icon name="up" size={24} /><strong>{tr("web.knowledge.drop")}</strong><span>{tr("web.knowledge.formats")}</span>
        <div>{choices.map(({ label, run }) => <button key={label} type="button" className="button sbtn" disabled={adding}
          onClick={run}>{label}</button>)}</div>
      </div>}
    </div>
    <div className="knowledge-foot">
      <span className="hint" role="status">{progress()}</span>
      {sources.length > 0 && <button type="button" className="text-button" disabled={adding || job.running}
        onClick={() => { void rebuild(); }}>{tr("web.knowledge.rebuild")}</button>}
    </div>
  </section>;
}

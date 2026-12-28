import { useT } from "../../../i18n";
import type { KnowledgeStatusView } from "../../../types";
import { HelpTip } from "../../ui/Drawer";
import { Tag } from "../capability";
import type { SectionContext } from "./entries";
import { kindModelEntry } from "./kindModels";

/** Keywords, vectors beside them, and a rerank model after both. */
export function KnowledgeMethods({ ctx, status }: { ctx: SectionContext; status: KnowledgeStatusView | null }) {
  const tr = useT();
  const kinds = ["embedding", "rerank"] as const;
  return <section className="knowledge-methods">
    <div className="knowledge-head"><h3>{tr("web.knowledge.methods")}</h3><HelpTip text={tr("web.knowledge.methods_hint")} /></div>
    <div className="settings-panel">
      <div className="settings-entry"><div className="settings-row srow">
        <div className="runtime-meta row-txt"><span className="settings-label row-t">{tr("web.knowledge.keyword")}</span>
          <p className="hint">{tr("web.knowledge.keyword_hint")}</p></div>
        <div className="row-ctl"><Tag>{tr("web.knowledge.always_on")}</Tag></div>
      </div></div>
      {kinds.map((kind) => <div key={kind} className="settings-entry">
        {kindModelEntry(ctx, `knowledge.${kind}_model`)?.node}
        {status?.[kind].problem && <p className="settings-problem" role="note">{status[kind].problem}</p>}
      </div>)}
    </div>
  </section>;
}

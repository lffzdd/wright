import { ArrowRight, Graph, SortAscending, TextAa } from "@phosphor-icons/react";
import { useT } from "../../../i18n";
import type { KnowledgeStatusView } from "../../../types";
import { HelpTip } from "../../ui/Drawer";
import { Tag } from "../capability";
import type { SectionContext } from "./entries";
import { FeatureModel } from "./FeatureModel";

/** How a search goes: keywords and vectors find passages side by side, then a rerank model orders them. */
export function KnowledgeMethods({ ctx, status }: { ctx: SectionContext; status: KnowledgeStatusView | null }) {
  const tr = useT();
  return <section className="knowledge-methods">
    <div className="knowledge-head"><h3>{tr("web.knowledge.methods")}</h3><HelpTip text={tr("web.knowledge.methods_hint")} /></div>
    <div className="knowledge-flow">
      <div className="knowledge-step">
        <span className="knowledge-step-name">{tr("web.knowledge.step_find")}</span>
        <div className="feature-card">
          <div className="feature-card-head"><TextAa size={18} aria-hidden="true" /><h4>{tr("web.knowledge.keyword")}</h4>
            <Tag>{tr("web.knowledge.always_on")}</Tag></div>
          <p>{tr("web.knowledge.keyword_hint")}</p>
        </div>
        <FeatureModel ctx={ctx} setting="knowledge.embedding_model" words="web.knowledge.embedding"
          icon={<Graph size={18} aria-hidden="true" />} problem={status?.embedding.problem} />
      </div>
      <ArrowRight className="knowledge-flow-arrow" size={18} aria-hidden="true" />
      <div className="knowledge-step">
        <span className="knowledge-step-name">{tr("web.knowledge.step_order")}</span>
        <FeatureModel ctx={ctx} setting="knowledge.rerank_model" words="web.knowledge.rerank"
          icon={<SortAscending size={18} aria-hidden="true" />} problem={status?.rerank.problem} />
      </div>
    </div>
  </section>;
}

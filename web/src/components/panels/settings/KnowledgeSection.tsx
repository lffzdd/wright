import { useT } from "../../../i18n";
import type { SectionContext } from "./entries";
import { KnowledgeMethods } from "./KnowledgeMethods";
import { KnowledgeSources } from "./KnowledgeSources";
import { KnowledgeTrySearch } from "./KnowledgeTrySearch";
import { useKnowledge } from "./useKnowledge";

/** The documents the agent may look things up in, how they are searched, and a trial search. */
export function KnowledgeSection({ ctx }: { ctx: SectionContext }) {
  const tr = useT();
  const modelOf = (kind: string) => String(ctx.runtime.item(`knowledge.${kind}_model`)?.value ?? "");
  const models = `${modelOf("embedding")} ${modelOf("rerank")}`;
  const knowledge = useKnowledge(ctx.projectId, models);
  const { status } = knowledge;
  const sources = [...status?.project?.sources ?? [], ...status?.everywhere.sources ?? []];
  return <div className="knowledge">
    <p className="hint">{tr("web.knowledge.intro")}</p>
    {knowledge.error && <p className="settings-problem" role="alert">{knowledge.error}</p>}
    {status && <KnowledgeSources key={ctx.projectId} knowledge={knowledge} status={status} />}
    <KnowledgeMethods ctx={ctx} status={status} />
    {sources.some((source) => source.documents > 0) && <KnowledgeTrySearch key={`${ctx.projectId} ${models}`} projectId={ctx.projectId} />}
  </div>;
}

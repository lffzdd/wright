import { useT } from "../../../i18n";
import type { KnowledgeSourceView, KnowledgeWhere } from "../../../types";
import { useSubPage } from "../../ui/SubPage";
import type { SectionContext } from "./entries";
import { KnowledgeFolder } from "./KnowledgeFolder";
import { KnowledgeMethods } from "./KnowledgeMethods";
import { KnowledgeSources } from "./KnowledgeSources";
import { KnowledgeTrySearch } from "./KnowledgeTrySearch";
import { removeSource } from "./removeSource";
import { useKnowledge } from "./useKnowledge";

/** The documents the agent may look things up in, how they are searched, and a trial search. */
export function KnowledgeSection({ ctx }: { ctx: SectionContext }) {
  const tr = useT();
  const modelOf = (kind: string) => String(ctx.runtime.item(`knowledge.${kind}_model`)?.value ?? "");
  const models = `${modelOf("embedding")} ${modelOf("rerank")}`;
  const knowledge = useKnowledge(ctx.projectId, models);
  const page = useSubPage<{ where: KnowledgeWhere; id: string }>();
  const { status } = knowledge;
  const sources = [...status?.project?.sources ?? [], ...status?.everywhere.sources ?? []];
  const where = page.open?.where ?? "project";
  const folder = page.open && status?.[where]?.sources.find((source) => source.id === page.open?.id && source.folder);
  const remove = async (source: KnowledgeSourceView) => {
    if (await removeSource(tr, knowledge, where, source)) page.back();
  };
  return <div className="knowledge" ref={page.ref}>
    {knowledge.error && <p className="settings-problem" role="alert">{knowledge.error}</p>}
    {folder && <KnowledgeFolder key={folder.id} projectId={ctx.projectId} where={where} source={folder}
      busy={Boolean(knowledge.adding)} onBack={page.back} onReload={() => { void knowledge.reload(); }}
      onRemove={() => { void remove(folder); }} />}
    <div hidden={Boolean(folder)}>
      {status && <KnowledgeSources key={ctx.projectId} knowledge={knowledge} status={status}
        onOpen={(place, id) => page.go({ where: place, id })} />}
      <KnowledgeMethods ctx={ctx} status={status} />
      {sources.some((source) => source.documents > 0) && <KnowledgeTrySearch key={`${ctx.projectId} ${models}`} projectId={ctx.projectId} />}
    </div>
  </div>;
}

import { useContext } from "react";
import { useT } from "../../i18n";
import { FoldedCardsContext } from "../cards/foldedCards";
import { MarkdownContent } from "../code/Markdown";
import { SubagentCall } from "./SubagentCall";
import { OpenSubagentContext, type SubagentInfo } from "./subagentIndex";
import { SubagentStepList } from "./SubagentStepList";
import { subagentAnswer } from "./subagentText";
import { usePinnedScroll } from "./usePinnedScroll";
import { useSubagentTimeline } from "./useSubagentTimeline";

/**
 * All of a subagent's work in a box that scrolls: its steps, then its answer. It follows the
 * latest step while the subagent runs, and rests at the start of the answer once there is one.
 */
export function SubagentPreview({ agent, callId }: { agent: SubagentInfo; callId?: string }) {
  const tr = useT();
  const onOpen = useContext(OpenSubagentContext) ?? undefined;
  const { data, failed } = useSubagentTimeline(agent, !agent.past);
  const scroll = usePinnedScroll(agent.status === "running");
  const answer = subagentAnswer(agent);
  return <div className="subagent-body">
    <div className="subagent-preview" tabIndex={0} role="region" aria-label={tr("web.subagent.preview")} {...scroll}>
      <div>
        {!agent.past && <FoldedCardsContext.Provider value={true}>
          <SubagentStepList agent={agent} items={data?.items ?? null} failed={failed} onOpen={onOpen} latest />
        </FoldedCardsContext.Provider>}
        {answer && <section className="subagent-conclusion" data-pin>
          <h5 className="subagent-section-label">{tr("web.subagent.answer")}</h5>
          <div className="subagent-answer markdown-body"><MarkdownContent content={answer} /></div>
        </section>}
      </div>
    </div>
    <SubagentCall agent={agent} callId={callId} />
  </div>;
}

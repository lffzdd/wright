import { Fragment, memo } from "react";
import { useT } from "../../i18n";
import type { ViewState } from "../../types";
import { AssistantMessage, ReasoningRow, UserMessage } from "../cards/Messages";
import { toolCardFromState } from "../cards/ToolCard";

type HistoryTurn = ViewState["history"][number];

function HistoryReply({ turn }: { turn: HistoryTurn }) {
  const tr = useT();
  if (turn.assistant) return <AssistantMessage text={turn.assistant} />;
  if (["failed", "cancelled", "interrupted"].includes(turn.status ?? "")) return null;
  return <p className="empty-small">{tr("web.no_answer")}</p>;
}

const HistoryTurnBlock = memo(function HistoryTurnBlock({ turn, index, sessionId }: {
  turn: HistoryTurn; index: number; sessionId?: string;
}) {
  const tr = useT();
  return <Fragment>
    {turn.user && <UserMessage text={turn.user} tocId={turn.turn_id || `history-${index}`} />}
    <div className="turn">
      {turn.tools?.map((tool) => toolCardFromState(tool, sessionId))}
      {turn.status === "failed" && <p className="form-error">{tr("web.turn_failed")}</p>}
      {turn.status === "cancelled" && <p className="form-error">{tr("web.turn_cancelled")}</p>}
      {turn.status === "interrupted" && <p className="empty-small">{tr("web.turn_interrupted")}</p>}
      <HistoryReply turn={turn} />
    </div>
  </Fragment>;
});

/** Sessions without a timeline record: turns from the summary history, then the running turn. */
export const HistoryTurns = memo(function HistoryTurns({ state }: { state: ViewState }) {
  const tr = useT();
  const sessionId = state.session?.session_id;
  const active = state.active_turn;
  return <>
    {state.history.map((turn, index) => (
      <HistoryTurnBlock key={turn.turn_id || index} turn={turn} index={index} sessionId={sessionId} />
    ))}
    {active && <>
      {active.prompt && <UserMessage text={active.prompt} tocId={active.turn_id ? `${active.turn_id}:user` : "active-user"} />}
      <div className="turn">
        {active.tools.map((tool) => toolCardFromState(tool, sessionId, undefined, true))}
        {active.reasoning && <ReasoningRow text={active.reasoning} live />}
        {active.content
          ? <AssistantMessage text={active.content} />
          : <p className="empty-small">{tr("web.working")}</p>}
      </div>
    </>}
  </>;
});

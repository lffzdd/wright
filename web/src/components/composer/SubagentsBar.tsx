import { formatTokens } from "../../numbers";
import { ArrowsSplit } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import type { ViewState } from "../../types";
import { StopSubagents } from "../timeline/StopSubagent";
import { SubagentContext, useSubagentView, type SubagentInfo } from "../timeline/subagentIndex";
import { subagentCounts } from "../timeline/subagentText";

const sum = (agents: SubagentInfo[], key: "steps" | "total_tokens") => (
  agents.reduce((total, agent) => total + (agent[key] ?? 0), 0)
);

/**
 * One line above the composer while subagents run: how many, how far, and one stop for all.
 * It counts the ones this turn started, plus any still running in the background from before.
 */
export function SubagentsBar({ state, onOpen }: { state: ViewState; onOpen: () => void }) {
  const tr = useT();
  const view = useSubagentView(state);
  const calls = new Set(state.active_turn?.tools.map((tool) => tool.call_id));
  const agents = [...view.index.values()].filter((agent) => !(agent.parent_id && view.index.has(agent.parent_id))
    && (agent.status === "running" || calls.has(agent.tool_call_id)));
  const running = agents.filter((agent) => agent.status === "running").length;
  if (!running) return null;
  const steps = sum(agents, "steps");
  const tokens = sum(agents, "total_tokens");
  return <SubagentContext.Provider value={view}>
    <div className="subagents-bar runbar">
      <ArrowsSplit size={14} aria-hidden="true" />
      <button type="button" className="rb-act" title={tr("web.subagent.open_overview")} onClick={onOpen}>
        {subagentCounts(agents, agents.length, tr)}
      </button>
      {steps > 0 && <span className="rb-tok">
        {tr(steps === 1 ? "web.subagent.steps_used_one" : "web.subagent.steps_used", { used: steps })}
      </span>}
      {tokens > 0 && <span className="rb-tok">{tr("web.subagent.tokens", { count: formatTokens(tokens) })}</span>}
      <StopSubagents agents={agents} all={running > 1} />
    </div>
  </SubagentContext.Provider>;
}

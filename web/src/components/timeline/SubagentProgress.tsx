import { CaretRight } from "@phosphor-icons/react";
import { useState } from "react";
import { useT } from "../../i18n";
import { toolCardFromState } from "../cards/ToolCard";
import { MarkdownContent } from "../code/Markdown";
import { formatTokens } from "../composer/RunStatus";
import { Icon } from "../ui/Icon";
import type { Segment } from "./steps";
import { useSubagents, type SubagentInfo } from "./subagentIndex";

const STATUSES = new Set(["running", "completed", "failed", "cancelled", "timed_out", "rejected"]);

/** One word for the card's state, matching tool cards: running, ok or failed. */
function tone(status: string) {
  if (status === "running") return "running";
  return status === "completed" ? "ok" : "failed";
}

function SubagentMeta({ agent }: { agent: SubagentInfo }) {
  const tr = useT();
  const parts: string[] = [];
  if (agent.steps !== null) {
    parts.push(agent.step_budget ? tr("web.subagent.steps", { used: agent.steps, budget: agent.step_budget })
      : tr("web.subagent.steps_used", { used: agent.steps }));
  }
  if (agent.tools.length) parts.push(tr("web.subagent.tool_count", { count: agent.tools.length }));
  if (agent.total_tokens) parts.push(tr("web.subagent.tokens", { count: formatTokens(agent.total_tokens) }));
  const current = agent.status === "running" ? agent.tools.at(-1) : undefined;
  if (current) parts.push(tr("web.subagent.current", { tool: current.name }));
  if (!parts.length) return null;
  return <p className="subagent-meta">{parts.join(" · ")}</p>;
}

function SubagentBody({ agent, sessionId }: { agent: SubagentInfo; sessionId?: string }) {
  const tr = useT();
  if (!agent.tools.length && !agent.content) {
    const empty = agent.live ? "web.subagent.no_activity" : "web.subagent.summary_only";
    return <p className="empty-small">{tr(empty)}</p>;
  }
  return <>
    {agent.tools.map((tool) => toolCardFromState(tool, sessionId, undefined, agent.status === "running"))}
    {agent.content && <div className="subagent-answer"><MarkdownContent content={agent.content} /></div>}
  </>;
}

/** What one subagent is doing or did: status, budget, why it stopped, and its own tool calls. */
export function SubagentCard({ agent, sessionId }: { agent: SubagentInfo; sessionId?: string }) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const status = STATUSES.has(agent.status) ? agent.status : "running";
  const failed = agent.status !== "running" && agent.status !== "completed";
  return <div className="tl-indent">
    <section className={`subagent-card${open ? " open" : ""}`} data-status={tone(status)}>
      <button type="button" className="subagent-head" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name="sparkle" size={14} className="subagent-icon" />
        <span className="subagent-label">{tr("web.subagent.label")}</span>
        <span className="subagent-task" title={agent.task}>{agent.task || agent.task_id}</span>
        <span className={`subagent-status${failed ? " fail-pill" : ""}`}>{tr(`web.subagent.status.${status}`)}</span>
        <CaretRight size={14} className="tool-chev" aria-hidden="true" />
      </button>
      <SubagentMeta agent={agent} />
      {failed && agent.error && <p className="subagent-error" role="status">{agent.error}</p>}
      {open && <div className="subagent-body"><SubagentBody agent={agent} sessionId={sessionId} /></div>}
    </section>
  </div>;
}

/** The subagents a spawn_agent call started, shown right under that call. */
export function SubagentProgress({ callId, sessionId }: { callId: string; sessionId?: string }) {
  const index = useSubagents();
  const agents = [...index.values()].filter((agent) => agent.tool_call_id === callId);
  return <>{agents.map((agent) => <SubagentCard key={agent.task_id} agent={agent} sessionId={sessionId} />)}</>;
}

/** Subagents that no spawn_agent card claims, such as ones from an older server. */
export function UnplacedSubagents({ placed, sessionId }: { placed: ReadonlySet<string>; sessionId?: string }) {
  const index = useSubagents();
  const agents = [...index.values()].filter((agent) => !agent.tool_call_id || !placed.has(agent.tool_call_id));
  return <>{agents.map((agent) => <SubagentCard key={agent.task_id} agent={agent} sessionId={sessionId} />)}</>;
}

/** Calls in the transcript that started a subagent, so its card can sit under them. */
export function spawnCallIds(segments: Segment[]): Set<string> {
  const ids = new Set<string>();
  for (const segment of segments) {
    if (segment.type !== "steps") continue;
    for (const step of segment.steps) {
      if (step.name !== "spawn_agent") continue;
      const id = step.item ? step.item.call_id || step.item.id : step.tool?.call_id;
      if (id) ids.add(id);
    }
  }
  return ids;
}

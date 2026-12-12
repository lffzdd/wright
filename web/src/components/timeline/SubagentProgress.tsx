import { CaretRight } from "@phosphor-icons/react";
import { useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { TimelineItem } from "../../types";
import { toolCardFromState, toolCardFromTimeline } from "../cards/ToolCard";
import { MarkdownContent } from "../code/Markdown";
import { formatTokens } from "../composer/RunStatus";
import { RequestHistoryDialog } from "../inspector/RequestHistoryDialog";
import { formatUsd } from "../panels/settings/fields";
import { cacheShare } from "../ui/CacheRate";
import { Icon } from "../ui/Icon";
import { RevealCallContext } from "./revealCall";
import type { Segment } from "./steps";
import { ancestorsOf, subagentTitle, useSubagents, useSubagentScope, type SubagentInfo } from "./subagentIndex";
import { useSubagentTimeline } from "./useSubagentTimeline";

const STATUSES = new Set(["running", "completed", "failed", "cancelled", "timed_out", "rejected"]);
const TOOL_KINDS = new Set(["tool", "shell", "edit"]);
/** Reasons the runtime records as codes, said the way a person would. */
const REASONS: Record<string, string> = {
  parent_cancelled: "web.subagent.reason.parent_cancelled",
  timeout: "web.subagent.reason.timeout",
};

/** A known status, or "running" for one this view does not name. */
export const knownStatus = (status: string) => (STATUSES.has(status) ? status : "running");

/** One word for the card's state: running, ok, stopped (someone stopped it) or failed. */
export function tone(status: string) {
  if (status === "running") return "running";
  if (status === "cancelled") return "stopped";
  return status === "completed" ? "ok" : "failed";
}

/** "3 steps · 12k tokens · 89% cached · $0.01", shared by the card and the Overview list. */
export function subagentProgress(agent: SubagentInfo, tr: ReturnType<typeof useT>, { cost = true } = {}) {
  const parts: string[] = [];
  const steps = agent.steps === 1 ? "web.subagent.steps_used_one" : "web.subagent.steps_used";
  if (agent.steps) parts.push(tr(steps, { used: agent.steps }));
  if (agent.total_tokens) parts.push(tr("web.subagent.tokens", { count: formatTokens(agent.total_tokens) }));
  const share = cacheShare(agent.cache_read_tokens ?? 0, agent.prompt_tokens ?? 0);
  if (share !== null && agent.cache_read_tokens) parts.push(tr("web.usage.cached", { percent: share }));
  if (cost && agent.cost_usd) parts.push(formatUsd(agent.cost_usd));
  const current = agent.status === "running" ? agent.tools.at(-1) : undefined;
  if (current) parts.push(tr("web.subagent.current", { tool: current.name }));
  return parts.join(" · ");
}

/** Why a subagent stopped early, in words rather than the runtime's code. */
function stopReason(agent: SubagentInfo, tr: ReturnType<typeof useT>) {
  if (agent.status === "running" || agent.status === "completed") return "";
  const key = REASONS[agent.error.trim()];
  return key ? tr(key) : agent.error;
}

/**
 * A subagent's steps in order: what the server has, then calls streamed in since.
 * Its messages in between show as text; a subagent it started sits under that call.
 */
function SubagentSteps({ agent, items, answer, sessionId }: {
  agent: SubagentInfo; items: TimelineItem[] | null; answer: string; sessionId?: string;
}) {
  const running = agent.status === "running";
  const shown = new Set<string>();
  const cards: ReactNode[] = [];
  for (const item of items ?? []) {
    if (TOOL_KINDS.has(item.kind)) {
      const callId = item.call_id || item.id;
      shown.add(callId);
      cards.push(toolCardFromTimeline(item, sessionId, false, running && item.phase === "running"));
      if (item.name === "spawn_agent") cards.push(<SubagentProgress key={`${callId}:agents`} callId={callId} />);
    } else if (item.kind === "text" && item.role === "assistant" && item.text?.trim()
      && item.text.trim() !== answer.trim()) {
      cards.push(<StepText key={item.id} text={item.text} />);
    }
  }
  for (const tool of agent.tools) {
    if (shown.has(tool.call_id)) continue;
    cards.push(toolCardFromState(tool, sessionId, undefined, running));
    if (tool.name === "spawn_agent") cards.push(<SubagentProgress key={`${tool.call_id}:agents`} callId={tool.call_id} />);
  }
  // What it is writing right now, before it lands in the kept steps.
  if (running && agent.content.trim()) cards.push(<StepText key="live" text={agent.content} />);
  return <>{cards}</>;
}

function StepText({ text }: { text: string }) {
  return <div className="subagent-step-text markdown-body"><MarkdownContent content={text} /></div>;
}

/** What the subagent was told, what it did, and, if it finished, what it answered. */
function SubagentBody({ agent }: { agent: SubagentInfo }) {
  const tr = useT();
  const scope = useSubagentScope();
  const { data, failed } = useSubagentTimeline(agent, true);
  const [requests, setRequests] = useState(false);
  // A subagent that stopped early has no answer: its note on work done so far is for the parent model.
  const answer = agent.status === "completed" ? agent.result || agent.content : "";
  const requestIds = scope?.open ? data?.requests ?? [] : [];
  return <div className="subagent-body">
    {agent.task && <section className="subagent-section">
      <div className="subagent-section-label">{tr("web.subagent.task")}</div>
      <p className="subagent-task-text">{agent.task}</p>
    </section>}
    <SubagentSteps agent={agent} items={data?.items ?? null} answer={answer} sessionId={scope?.sessionId} />
    {failed && !data && <p className="hint" role="status">{tr("web.subagent.load_failed")}</p>}
    {answer && <section className="subagent-section">
      <div className="subagent-section-label">{tr("web.subagent.answer")}</div>
      <div className="subagent-answer markdown-body"><MarkdownContent content={answer} /></div>
    </section>}
    {requestIds.length > 0 && <div className="subagent-foot">
      <button type="button" className="text-button" onClick={() => setRequests(true)}>
        {tr("web.subagent.requests", { count: requestIds.length })}
      </button>
    </div>}
    {requests && scope && <RequestHistoryDialog sessionId={scope.sessionId} requestIds={requestIds}
      onClose={() => setRequests(false)} />}
  </div>;
}

/** Stop for a running subagent of an open session; it reports back to its parent as cancelled. */
function StopSubagent({ agent }: { agent: SubagentInfo }) {
  const tr = useT();
  const scope = useSubagentScope();
  const [asked, setAsked] = useState(false);
  if (agent.status !== "running" || !scope?.open) return null;
  return <button type="button" className="button ghost subagent-stop" disabled={asked} onClick={() => {
    setAsked(true);
    api.cancelSubagent(scope.sessionId, agent.task_id).catch(() => setAsked(false));
  }}>
    {tr(asked ? "web.subagent.stopping" : "web.stop")}
  </button>;
}

/** Opens when a reveal points at it or at a subagent it started, then shows itself. */
function useRevealed(agent: SubagentInfo, open: () => void) {
  const index = useSubagents();
  const reveal = useContext(RevealCallContext);
  const box = useRef<HTMLDivElement>(null);
  const target = reveal?.agentTaskId;
  const request = reveal?.request;
  useEffect(() => {
    if (!target) return;
    if (target !== agent.task_id && !ancestorsOf(index, target).includes(agent.task_id)) return;
    open();
    // A nested card renders only once this one opens, so the timeline's own scroll cannot reach it.
    if (target !== agent.task_id) return;
    const frame = requestAnimationFrame(() => box.current?.scrollIntoView?.({ block: "center", behavior: "smooth" }));
    return () => cancelAnimationFrame(frame);
  }, [target, request, agent.task_id, index, open]);
  return box;
}

/** A stable callback, so the reveal effect does not run again on every render. */
function useCallbackOnce(callback: () => void) {
  const ref = useRef(callback);
  ref.current = callback;
  const [stable] = useState(() => () => ref.current());
  return stable;
}

/** What one subagent is doing or did: its name, state, cost, why it stopped, and its own steps. */
export function SubagentCard({ agent }: { agent: SubagentInfo }) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const box = useRevealed(agent, useCallbackOnce(() => setOpen(true)));
  const status = knownStatus(agent.status);
  const title = subagentTitle(agent);
  const progress = subagentProgress(agent, tr);
  const reason = stopReason(agent, tr);
  return <div className="tl-indent" data-agent-task-id={agent.task_id} ref={box}>
    <section className={`subagent-card${open ? " open" : ""}`} data-status={tone(status)}>
      <div className="subagent-headrow">
        <button type="button" className="subagent-head" aria-expanded={open} onClick={() => setOpen(!open)}>
          <Icon name="sparkle" size={14} className="subagent-icon" />
          <span className="subagent-label">{tr("web.subagent.label")}</span>
          <span className="subagent-task" title={agent.task}>{title}</span>
          <span className={`subagent-status${tone(status) === "failed" ? " fail-pill" : ""}`}>
            {tr(`web.subagent.status.${status}`)}
          </span>
          <CaretRight size={14} className="tool-chev" aria-hidden="true" />
        </button>
        <StopSubagent agent={agent} />
      </div>
      {(progress || reason) && <p className="subagent-meta">
        {progress}
        {reason && <span className="subagent-reason">{progress ? " · " : ""}{reason}</span>}
      </p>}
      {open && <SubagentBody agent={agent} />}
    </section>
  </div>;
}

/** The subagents a spawn_agent call started, shown right under that call. */
export function SubagentProgress({ callId }: { callId: string }) {
  const index = useSubagents();
  const agents = [...index.values()].filter((agent) => agent.tool_call_id === callId);
  return <>{agents.map((agent) => <SubagentCard key={agent.task_id} agent={agent} />)}</>;
}

/**
 * Subagents that no spawn_agent card claims, such as ones from an older server.
 * One started by another subagent shows inside that subagent's card instead.
 */
export function UnplacedSubagents({ placed }: { placed: ReadonlySet<string> }) {
  const index = useSubagents();
  const agents = [...index.values()].filter((agent) => !(agent.parent_id && index.has(agent.parent_id))
    && (!agent.tool_call_id || !placed.has(agent.tool_call_id)));
  return <>{agents.map((agent) => <SubagentCard key={agent.task_id} agent={agent} />)}</>;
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

import { CaretRight, SidebarSimple, StopCircle } from "@phosphor-icons/react";
import { useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { TimelineItem } from "../../types";
import { toolCardFromState, toolCardFromTimeline } from "../cards/ToolCard";
import { MarkdownContent } from "../code/Markdown";
import { formatTokens } from "../composer/RunStatus";
import { formatUsd } from "../panels/settings/fields";
import { Icon } from "../ui/Icon";
import { RevealCallContext } from "./revealCall";
import type { Segment } from "./steps";
import { ancestorsOf, useSubagents, useSubagentScope, type SubagentInfo } from "./subagentIndex";
import { SubagentSheet } from "./SubagentSheet";
import { useSubagentTimeline } from "./useSubagentTimeline";

const STATUSES = new Set(["running", "completed", "failed", "cancelled", "timed_out", "rejected"]);
const TOOL_KINDS = new Set(["tool", "shell", "edit"]);

/** A known status, or "running" for one this view does not name. */
export const knownStatus = (status: string) => (STATUSES.has(status) ? status : "running");

/** One word for the card's state, matching tool cards: running, ok or failed. */
export function tone(status: string) {
  if (status === "running") return "running";
  return status === "completed" ? "ok" : "failed";
}

/** "3/20 steps · 12k tokens · $0.01", shared by the card, the side view and the Overview list. */
export function subagentProgress(agent: SubagentInfo, tr: ReturnType<typeof useT>) {
  const parts: string[] = [];
  if (agent.steps !== null) {
    parts.push(agent.step_budget ? tr("web.subagent.steps", { used: agent.steps, budget: agent.step_budget })
      : tr("web.subagent.steps_used", { used: agent.steps }));
  }
  if (agent.total_tokens) parts.push(tr("web.subagent.tokens", { count: formatTokens(agent.total_tokens) }));
  if (agent.cost_usd) parts.push(formatUsd(agent.cost_usd));
  const current = agent.status === "running" ? agent.tools.at(-1) : undefined;
  if (current) parts.push(tr("web.subagent.current", { tool: current.name }));
  return parts.join(" · ");
}

/**
 * A subagent's steps in order: what the server has, then calls streamed in since.
 * Its messages in between show as text; a subagent it started sits under that call.
 * The final answer is left to the caller.
 */
export function SubagentTranscript({ agent, items, answer, sessionId }: {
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
      cards.push(<div key={item.id} className="subagent-step-text markdown-body">
        <MarkdownContent content={item.text} />
      </div>);
    }
  }
  for (const tool of agent.tools) {
    if (shown.has(tool.call_id)) continue;
    cards.push(toolCardFromState(tool, sessionId, undefined, running));
    if (tool.name === "spawn_agent") cards.push(<SubagentProgress key={`${tool.call_id}:agents`} callId={tool.call_id} />);
  }
  return <>{cards}</>;
}

/** What the subagent was told, what it did, and what it answered. */
export function SubagentBody({ agent, items }: { agent: SubagentInfo; items: TimelineItem[] | null }) {
  const tr = useT();
  const sessionId = useSubagentScope()?.sessionId;
  const answer = agent.result || agent.content;
  return <>
    {agent.task && <section className="subagent-section">
      <div className="subagent-section-label">{tr("web.subagent.task")}</div>
      <p className="subagent-task-text">{agent.task}</p>
    </section>}
    <SubagentTranscript agent={agent} items={items} answer={answer} sessionId={sessionId} />
    {answer && <section className="subagent-section">
      <div className="subagent-section-label">{tr("web.subagent.answer")}</div>
      <div className="subagent-answer markdown-body"><MarkdownContent content={answer} /></div>
    </section>}
  </>;
}

/** Stop for a running subagent of an open session; it reports back to its parent as cancelled. */
export function StopSubagent({ agent }: { agent: SubagentInfo }) {
  const tr = useT();
  const scope = useSubagentScope();
  const [asked, setAsked] = useState(false);
  if (agent.status !== "running" || !scope?.open) return null;
  const label = tr("web.subagent.stop");
  return <button type="button" className="icon-button subagent-action" disabled={asked} aria-label={label}
    title={label} onClick={() => {
      setAsked(true);
      api.cancelSubagent(scope.sessionId, agent.task_id).catch(() => setAsked(false));
    }}>
    <StopCircle size={14} aria-hidden="true" />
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

/** What one subagent is doing or did: status, budget, why it stopped, and its own steps. */
export function SubagentCard({ agent }: { agent: SubagentInfo }) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const [sheet, setSheet] = useState(false);
  const box = useRevealed(agent, useCallbackOnce(() => setOpen(true)));
  const { data } = useSubagentTimeline(agent, open);
  const status = knownStatus(agent.status);
  const failed = agent.status !== "running" && agent.status !== "completed";
  const progress = subagentProgress(agent, tr);
  return <div className="tl-indent" data-agent-task-id={agent.task_id} ref={box}>
    <section className={`subagent-card${open ? " open" : ""}`} data-status={tone(status)}>
      <div className="subagent-headrow">
        <button type="button" className="subagent-head" aria-expanded={open} onClick={() => setOpen(!open)}>
          <Icon name="sparkle" size={14} className="subagent-icon" />
          <span className="subagent-label">{tr("web.subagent.label")}</span>
          <span className="subagent-task" title={agent.task}>{agent.task || agent.task_id}</span>
          <span className={`subagent-status${failed ? " fail-pill" : ""}`}>{tr(`web.subagent.status.${status}`)}</span>
          <CaretRight size={14} className="tool-chev" aria-hidden="true" />
        </button>
        <StopSubagent agent={agent} />
        <button type="button" className="icon-button subagent-action" aria-label={tr("web.subagent.open_side")}
          title={tr("web.subagent.open_side")} onClick={() => setSheet(true)}>
          <SidebarSimple size={14} aria-hidden="true" />
        </button>
      </div>
      {progress && <p className="subagent-meta">{progress}</p>}
      {failed && agent.error && <p className="subagent-error" role="status">{agent.error}</p>}
      {open && <div className="subagent-body"><SubagentBody agent={agent} items={data?.items ?? null} /></div>}
    </section>
    {sheet && <SubagentSheet agent={agent} onClose={() => setSheet(false)} />}
  </div>;
}

/** A stable callback, so the reveal effect does not run again on every render. */
function useCallbackOnce(callback: () => void) {
  const ref = useRef(callback);
  ref.current = callback;
  const [stable] = useState(() => () => ref.current());
  return stable;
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

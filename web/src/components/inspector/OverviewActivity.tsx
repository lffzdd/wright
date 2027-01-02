import {
  useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode, type RefObject,
} from "react";
import { useCopyFeedback } from "../../app/useCopyFeedback";
import { useT } from "../../i18n";
import type { ShellCall } from "../cards/ToolCard";
import { callDuration, callFailed, callRunning, callWaiting } from "../terminal/agentCalls";
import { SubagentGlyph } from "../timeline/SubagentGlyph";
import { subagentTitle, type SubagentInfo } from "../timeline/subagentIndex";
import {
  subagentElapsed, subagentProgress, subagentStatus, subagentSteps, subagentTone, type SubagentTone,
} from "../timeline/subagentText";
import { Icon, type IconName } from "../ui/Icon";
import { useNow } from "../ui/useNow";

/** One subagent or command: its state as a mark, what it is, how it went; on hover, the way to it in the chat. */
export function ActivityRow({
  tone, mark, status, title, code = false, expanded, children, onClick, onLocate, onDelete,
}: {
  tone: SubagentTone;
  /** In place of the mark of its tone. */
  mark?: IconName;
  status: string;
  title: string;
  code?: boolean;
  /** Set when the row opens in place rather than leading to its own page. */
  expanded?: boolean;
  children: ReactNode;
  onClick: () => void;
  onLocate?: () => void;
  onDelete?: () => void;
}) {
  const tr = useT();
  const deleteLabel = `${tr("web.delete_session")}: ${title}`;
  const locateLabel = tr("web.terminal.show_call");
  return <div className="activity-item" data-tone={tone}>
    <button type="button" className="activity-row" onClick={onClick} title={title} aria-expanded={expanded}>
      {mark ? <Icon name={mark} size={14} className="activity-mark" /> : <SubagentGlyph tone={tone} />}
      <span className={`activity-name${code ? " mono" : ""}`}>{children}</span>
      <span className="activity-status">{status}</span>
    </button>
    {onLocate && <button type="button" className="icon-button activity-locate" onClick={onLocate}
      aria-label={locateLabel} title={locateLabel}><Icon name="locate" size={14} /></button>}
    {onDelete && <button type="button" className="icon-button activity-locate" onClick={onDelete}
      aria-label={deleteLabel} title={tr("web.delete_session")}><Icon name="trash" size={14} /></button>}
  </div>;
}

/** Everything of one kind, in a card whose list scrolls under its heading; the cards share the panel's height. */
export function ActivityCard({ icon, label, count, running, scroll, children }: {
  icon: IconName; label: string; count: number; running: number; scroll?: RefObject<number>; children: ReactNode;
}) {
  const tr = useT();
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => { if (box.current && scroll) box.current.scrollTop = scroll.current; }, [scroll]);
  return <section className="activity-card" aria-label={label} style={{ "--rows": count } as CSSProperties}>
    <header><Icon name={icon} size={15} /><h3>{label}</h3><small>{count}</small>
      {running > 0 && <span>{tr("web.subagent.group.running", { count: running })}</span>}</header>
    <div ref={box} className="activity-list"
      onScroll={(event) => { if (scroll) scroll.current = event.currentTarget.scrollTop; }}>{children}</div>
  </section>;
}

/** Those still running go ahead of the rest. */
function runningFirst<T>(items: T[], running: (item: T) => boolean): T[] {
  return [...items.filter(running), ...items.filter((item) => !running(item))];
}

const agentRunning = (agent: SubagentInfo) => agent.status === "running";

/** `agents` are newest first; each opens its details. */
export function SubagentActivity({ agents, scroll, onOpen, locate }: {
  agents: SubagentInfo[]; scroll: RefObject<number>; onOpen: (taskId: string) => void;
  locate: (agent: SubagentInfo) => (() => void) | undefined;
}) {
  const tr = useT();
  const running = agents.filter(agentRunning).length;
  const now = useNow(running > 0);
  return <ActivityCard icon="agents" label={tr("web.subagents")} count={agents.length} running={running}
    scroll={scroll}>
    {runningFirst(agents, agentRunning).map((agent) => {
      const tone = subagentTone(agent);
      const state = tr(`web.subagent.status.${subagentStatus(agent)}`);
      // The mark says it is running or done; how far and how long is the news. Other states are spelled out.
      const work = [agent.rounds > 1 ? tr("web.subagent.rounds", { count: agent.rounds }) : subagentSteps(agent, tr), subagentElapsed(agent, now)].filter(Boolean).join(" · ");
      return <ActivityRow key={agent.task_id} tone={tone} status={(["ok", "running"].includes(tone) && work) || state}
        title={[state, subagentProgress(agent, tr, now)].filter(Boolean).join(" · ")}
        onClick={() => onOpen(agent.task_id)} onLocate={locate(agent)}>{[agent.agent, subagentTitle(agent)].filter(Boolean).join(" · ")}</ActivityRow>;
    })}
  </ActivityCard>;
}

function commandTone(call: ShellCall): SubagentTone {
  if (callWaiting(call)) return "warn";
  if (callRunning(call)) return "running";
  return callFailed(call) ? "failed" : "ok";
}

function commandStatus(call: ShellCall, tr: ReturnType<typeof useT>): string {
  if (callWaiting(call)) return tr("web.subagent.status.waiting");
  if (callRunning(call)) return tr("web.status.running");
  if (call.refused) return tr("web.tool_denied");
  if (call.ended && !callFailed(call)) return tr("web.command.ended");
  if (call.backgroundId && !call.ended && !callFailed(call)) return tr("web.command.background");
  if (!callFailed(call)) return callDuration(call) || tr("web.status.completed");
  return call.code === null ? tr("web.status.failed") : tr("web.exit_code", { code: call.code });
}

type OnFix = (call: ShellCall) => void;

function CommandDetail({ call, onFix }: { call: ShellCall; onFix?: OnFix }) {
  const tr = useT();
  const box = useRef<HTMLDivElement>(null);
  const { copied, copy } = useCopyFeedback(1800);
  const copyLabel = tr(copied ? "web.copied" : "web.terminal.copy_command");
  // Opened near the end of the list, it would unfold out of sight.
  useEffect(() => { box.current?.scrollIntoView?.({ block: "nearest" }); }, []);
  return <div ref={box} className="activity-open">
    <div className="activity-cmd-head">
      <code className="activity-cmd-line">{`$ ${call.command}`}</code>
      <span className="activity-cmd-actions">
        {callFailed(call) && !call.refused && onFix && <button type="button" className="text-button agent-command-fix"
          onClick={() => onFix(call)}>{tr("web.terminal.ask_fix")}</button>}
        {call.command && <button type="button" className="icon-button" aria-label={copyLabel}
          data-tip={copyLabel} onClick={() => { void copy(call.command); }}>
          <Icon name={copied ? "check" : "copy"} size={12} /></button>}
      </span>
    </div>
    <pre className="term-body activity-cmd-output">{call.output || tr("web.terminal.no_output")}</pre>
  </div>;
}

/** `calls` are newest first; each opens its output in place, one at a time. */
export function CommandActivity({ calls, onFix, locate }: {
  calls: ShellCall[]; onFix?: OnFix; locate: (call: ShellCall) => (() => void) | undefined;
}) {
  const tr = useT();
  const [opened, setOpened] = useState<string | null>(null);
  return <ActivityCard icon="terminal" label={tr("web.overview.commands")} count={calls.length}
    running={calls.filter(callRunning).length}>
    {runningFirst(calls, (call) => callWaiting(call) || callRunning(call)).map((call) => {
      const open = opened === call.callId;
      return <div key={call.callId} className={`activity-entry${open ? " open" : ""}`}>
        <ActivityRow tone={commandTone(call)} status={commandStatus(call, tr)} code={!call.note} title={call.command}
          expanded={open} onClick={() => setOpened(open ? null : call.callId)} onLocate={locate(call)}>
          {call.note || call.command}</ActivityRow>
        {open && <CommandDetail call={call} onFix={onFix} />}
      </div>;
    })}
  </ActivityCard>;
}

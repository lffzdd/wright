import { useState } from "react";
import { useT } from "../../i18n";
import type { ShellCall } from "../cards/ToolCard";
import { useCopyFeedback } from "../../app/useCopyFeedback";
import { Icon } from "../ui/Icon";
import { SegmentedControl } from "../ui/SegmentedControl";
import { callDuration, callFailed, callRunning, callWaiting } from "./agentCalls";

type Filter = "all" | "failed";

function StatusIcon({ call }: { call: ShellCall }) {
  if (callRunning(call)) return <span className="agent-command-spin" aria-hidden="true" />;
  if (callWaiting(call)) return <Icon name="shield" size={13} />;
  return <Icon name={callFailed(call) ? "alert" : "check"} size={13} />;
}

type Actions = {
  onShow?: (callId: string) => void;
  onRun?: (command: string) => void;
  onFix?: (call: ShellCall) => void;
};

/** How a command ended, and what can be done with it. */
export function CommandMeta({ call, onShow, onRun, onFix }: Actions & { call: ShellCall }) {
  const tr = useT();
  const { copied, copy } = useCopyFeedback(1800);
  const copyLabel = tr(copied ? "web.copied" : "web.terminal.copy_command");
  return <div className="agent-command-meta">
    {callWaiting(call) && <span>{tr("web.subagent.status.waiting")}</span>}
    {call.refused && <span className="agent-command-code err">{tr("web.tool_denied")}</span>}
    {call.code !== null && <span className={`agent-command-code ${call.code === 0 ? "ok" : "err"}`}>
      {tr("web.exit_code", { code: call.code })}</span>}
    {call.backgroundId && <span>{tr(call.ended ? "web.command.ended" : "web.command.background")}</span>}
    {call.durationMs !== null && !call.backgroundId && <span>{callDuration(call)}</span>}
    <span className="agent-command-actions">
      {call.command && <button type="button" className="icon-button" aria-label={copyLabel}
        data-tip={copyLabel} onClick={() => { void copy(call.command); }}>
        <Icon name={copied ? "check" : "copy"} size={12} /></button>}
      {call.command && onRun && <button type="button" className="icon-button" aria-label={tr("web.terminal.run_in_shell")}
        data-tip={tr("web.terminal.run_in_shell")} onClick={() => onRun(call.command)}><Icon name="retry" size={12} /></button>}
      {onShow && <button type="button" className="icon-button" aria-label={tr("web.terminal.show_call")}
        data-tip={tr("web.terminal.show_call")} onClick={() => onShow(call.callId)}><Icon name="locate" size={12} /></button>}
      {callFailed(call) && !call.refused && onFix && <button type="button" className="text-button agent-command-fix"
        onClick={() => onFix(call)}>{tr("web.terminal.ask_fix")}</button>}
    </span>
  </div>;
}

export function CommandOutput({ call }: { call: ShellCall }) {
  const tr = useT();
  return <pre className="term-body agent-command-output">
    {call.note && <span className="agent-command-full">{`$ ${call.command}\n\n`}</span>}
    {call.output || tr("web.terminal.no_output")}
  </pre>;
}

function CommandRow({ call, open, onToggle, ...actions }: Actions & {
  call: ShellCall;
  open: boolean;
  onToggle: () => void;
}) {
  let state = callFailed(call) ? "err" : "ok";
  if (callRunning(call) || callWaiting(call)) state = "run";
  return <li className={`agent-command ${state}${open ? " open" : ""}`}>
    <button type="button" className="agent-command-title" aria-expanded={open} onClick={onToggle}>
      <span className="agent-command-status"><StatusIcon call={call} /></span>
      {call.note ? <span className="agent-command-text" title={call.command}>{call.note}</span>
        : <code className="agent-command-text" title={call.command}>{call.command}</code>}
      <Icon name="chevron" size={12} className="agent-command-chevron" />
    </button>
    <CommandMeta call={call} {...actions} />
    {open && <CommandOutput call={call} />}
  </li>;
}

/** The shell commands the agent ran in this session, in the order given. */
export function AgentCommands({ calls, ...actions }: Actions & { calls: ShellCall[] }) {
  const tr = useT();
  const [filter, setFilter] = useState<Filter>("all");
  const [opened, setOpened] = useState<Set<string>>(() => new Set());
  const failures = calls.filter(callFailed).length;
  const shown = filter === "failed" ? calls.filter(callFailed) : calls;
  const toggle = (callId: string) => setOpened((current) => {
    const next = new Set(current);
    if (next.has(callId)) next.delete(callId); else next.add(callId);
    return next;
  });
  if (!calls.length) return <p className="hint agent-commands-empty">{tr("web.terminal.empty")}</p>;
  return <div className="agent-commands">
    <div className="agent-commands-filter">
      <SegmentedControl ariaLabel={tr("web.terminal.filter")} value={filter} onChange={setFilter} options={[
        { value: "all", label: tr("web.terminal.filter_all", { count: calls.length }) },
        { value: "failed", label: tr("web.terminal.filter_failed", { count: failures }) },
      ]} />
    </div>
    {shown.length ? <ul className="agent-command-list">
      {shown.map((call) => <CommandRow key={call.callId} call={call} open={opened.has(call.callId)}
        onToggle={() => toggle(call.callId)} {...actions} />)}
    </ul> : <p className="hint">{tr("web.terminal.no_failures")}</p>}
  </div>;
}

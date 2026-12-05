import { useState } from "react";
import { useT } from "../../i18n";
import type { ShellCall } from "../cards/ToolCard";
import { copyText } from "../../app/browser";
import { Icon } from "../ui/Icon";
import { SegmentedControl } from "../ui/SegmentedControl";

type Filter = "all" | "failed";

const failed = (call: ShellCall) => call.phase === "failed" || (call.code !== null && call.code !== 0);
const running = (call: ShellCall) => call.phase === "running";

function seconds(ms: number | null) {
  if (ms === null) return "";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;
}

function StatusIcon({ call }: { call: ShellCall }) {
  if (running(call)) return <span className="agent-command-spin" aria-hidden="true" />;
  return <Icon name={failed(call) ? "alert" : "check"} size={13} />;
}

function CommandRow({ call, open, onToggle, onShow, onRun, onFix }: {
  call: ShellCall;
  open: boolean;
  onToggle: () => void;
  onShow?: (callId: string) => void;
  onRun?: (command: string) => void;
  onFix?: (call: ShellCall) => void;
}) {
  const tr = useT();
  let state = failed(call) ? "err" : "ok";
  if (running(call)) state = "run";
  return <li className={`agent-command ${state}${open ? " open" : ""}`}>
    <button type="button" className="agent-command-title" aria-expanded={open} onClick={onToggle}>
      <span className="agent-command-status"><StatusIcon call={call} /></span>
      <code className="agent-command-text" title={call.command}>{call.command || tr("web.terminal.no_command")}</code>
      <Icon name="chevron" size={12} className="agent-command-chevron" />
    </button>
    <div className="agent-command-meta">
      {call.code !== null && <span className={`agent-command-code ${call.code === 0 ? "ok" : "err"}`}>
        {tr("web.exit_code", { code: call.code })}</span>}
      {call.durationMs !== null && <span>{seconds(call.durationMs)}</span>}
      <span className="agent-command-actions">
        {call.command && <button type="button" className="icon-button" aria-label={tr("web.terminal.copy_command")}
          title={tr("web.terminal.copy_command")} onClick={() => { copyText(call.command).catch(() => undefined); }}>
          <Icon name="copy" size={12} /></button>}
        {call.command && onRun && <button type="button" className="icon-button" aria-label={tr("web.terminal.run_in_shell")}
          title={tr("web.terminal.run_in_shell")} onClick={() => onRun(call.command)}><Icon name="retry" size={12} /></button>}
        {onShow && <button type="button" className="icon-button" aria-label={tr("web.terminal.show_call")}
          title={tr("web.terminal.show_call")} onClick={() => onShow(call.callId)}><Icon name="eye" size={12} /></button>}
        {failed(call) && onFix && <button type="button" className="text-button agent-command-fix"
          onClick={() => onFix(call)}>{tr("web.terminal.ask_fix")}</button>}
      </span>
    </div>
    {open && <pre className="term-body agent-command-output">{call.output || tr("web.terminal.no_output")}</pre>}
  </li>;
}

/** The shell commands the agent ran in this session, newest last. */
export function AgentCommands({ calls, onShow, onRun, onFix }: {
  calls: ShellCall[];
  onShow?: (callId: string) => void;
  onRun?: (command: string) => void;
  onFix?: (call: ShellCall) => void;
}) {
  const tr = useT();
  const [filter, setFilter] = useState<Filter>("all");
  const [opened, setOpened] = useState<Set<string>>(() => new Set());
  const failures = calls.filter(failed).length;
  const shown = filter === "failed" ? calls.filter(failed) : calls;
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
        onToggle={() => toggle(call.callId)} onShow={onShow} onRun={onRun} onFix={onFix} />)}
    </ul> : <p className="hint">{tr("web.terminal.no_failures")}</p>}
  </div>;
}

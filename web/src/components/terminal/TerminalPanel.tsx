import { useEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent as ReactPointerEvent } from "react";
import { useT } from "../../i18n";
import {
  TERMINAL_HEIGHT_DEFAULT, TERMINAL_RATIO_DEFAULT, type TerminalPanelState,
} from "../../app/useTerminalPanel";
import type { ShellCall } from "../cards/ToolCard";
import { confirmDialog } from "../ui/dialogs";
import { Icon } from "../ui/Icon";
import { InlineRename } from "../ui/InlineRename";
import { AgentCommands } from "./AgentCommands";
import { ShellView, type ShellInput } from "./ShellView";
import type { UserShells } from "./useUserShells";

const AGENT = "agent";
const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));

/** Drag the top edge to resize; the size is a share of the inspector, or pixels under the conversation. */
function useResizeDrag(panel: TerminalPanelState) {
  const cleanup = useRef<(() => void) | null>(null);
  useEffect(() => () => { cleanup.current?.(); }, []);
  return (event: ReactPointerEvent<HTMLElement>) => {
    const parent = event.currentTarget.closest(".terminal-panel")?.parentElement;
    if (!parent || event.button !== 0) return;
    event.preventDefault();
    cleanup.current?.();
    const rect = parent.getBoundingClientRect();
    const move = (moveEvent: PointerEvent) => {
      const size = rect.bottom - moveEvent.clientY;
      if (panel.placement === "inspector") panel.setRatio(clamp(size / rect.height, 0.2, 0.85));
      else panel.setHeight(Math.round(clamp(size, 120, rect.height * 0.85)));
    };
    const stop = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", stop);
      window.removeEventListener("pointercancel", stop);
      document.body.classList.remove("terminal-resizing");
      cleanup.current = null;
    };
    cleanup.current = stop;
    document.body.classList.add("terminal-resizing");
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", stop);
    window.addEventListener("pointercancel", stop);
  };
}

function ShellTab({ title, running, busy, active, onSelect, onClose, onRename }: {
  title: string;
  running: boolean;
  busy: boolean;
  active: boolean;
  onSelect: () => void;
  onClose: () => void;
  onRename: (title: string) => void;
}) {
  const tr = useT();
  const [renaming, setRenaming] = useState(false);
  return <div className={`terminal-tab${active ? " on" : ""}`} role="presentation">
    {renaming
      ? <InlineRename value={title} label={tr("web.terminal.rename")} className="terminal-tab-rename"
        onSubmit={(next) => { setRenaming(false); onRename(next); }} onCancel={() => setRenaming(false)} />
      : <button type="button" role="tab" aria-selected={active} className="terminal-tab-name" onClick={onSelect}
        onDoubleClick={() => setRenaming(true)} title={tr("web.terminal.rename_hint")}>
        {running ? <span className={`terminal-live${busy ? " busy" : ""}`} aria-hidden="true" />
          : <Icon name="terminal" size={12} />}
        <span>{title}</span>
        {busy && <span className="sr-only">{tr("web.terminal.shell_busy")}</span>}
      </button>}
    <button type="button" className="terminal-tab-close" aria-label={tr("web.terminal.close_shell", { name: title })}
      onClick={onClose}><Icon name="x" size={11} /></button>
  </div>;
}

/** The terminal: the agent's commands and the person's own shells, in tabs. */
export function TerminalPanel({ panel, shells, calls, onShow, onFix }: {
  panel: TerminalPanelState;
  shells: UserShells;
  calls: ShellCall[];
  onShow?: (callId: string) => void;
  onFix?: (call: ShellCall) => void;
}) {
  const tr = useT();
  const [active, setActive] = useState<string>(AGENT);
  const [inputs, setInputs] = useState<Record<string, ShellInput>>({});
  const startDrag = useResizeDrag(panel);
  const current = shells.shells.find((item) => item.terminal_id === active);
  const tab = current ? active : AGENT;
  const runningCalls = calls.some((call) => call.phase === "running");
  const newShell = async () => {
    const shell = await shells.open();
    if (shell) setActive(shell.terminal_id);
    return shell;
  };
  const runInShell = async (command: string) => {
    const target = current?.running ? current : await newShell();
    if (!target) return;
    setActive(target.terminal_id);
    const id = target.terminal_id;
    setInputs((map) => ({ ...map, [id]: { text: `${command}\r`, request: (map[id]?.request ?? 0) + 1 } }));
  };
  const size = panel.placement === "inspector"
    ? { "--terminal-share": String(panel.ratio) } : { "--terminal-height": `${panel.height}px` };
  const docked = panel.placement === "inspector";
  const resetSize = () => (docked ? panel.setRatio(TERMINAL_RATIO_DEFAULT) : panel.setHeight(TERMINAL_HEIGHT_DEFAULT));
  const onGripKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown" && event.key !== "Home" && event.key !== "End" && event.key !== "Enter") return;
    event.preventDefault();
    if (event.key === "Enter") { resetSize(); return; }
    if (docked) {
      if (event.key === "Home") panel.setRatio(0.2);
      else if (event.key === "End") panel.setRatio(0.85);
      else panel.setRatio(clamp(panel.ratio + (event.key === "ArrowUp" ? 0.05 : -0.05), 0.2, 0.85));
    } else {
      if (event.key === "Home") panel.setHeight(120);
      else if (event.key === "End") panel.setHeight(520);
      else panel.setHeight(Math.round(clamp(panel.height + (event.key === "ArrowUp" ? 24 : -24), 120, 720)));
    }
  };
  const closeShell = async (item: UserShells["shells"][number]) => {
    if (item.busy) {
      const ok = await confirmDialog({
        title: tr("web.terminal.close_busy_confirm", { name: item.title }),
        danger: true,
      });
      if (!ok) return;
    }
    if (tab === item.terminal_id) setActive(AGENT);
    shells.close(item.terminal_id).catch(() => undefined);
  };
  return <section className={`terminal-panel ${panel.placement}${panel.collapsed ? " collapsed" : ""}${panel.maximized ? " max" : ""}`}
    style={size as CSSProperties} aria-label={tr("web.terminal.title")} data-testid="terminal">
    {!panel.collapsed && !panel.maximized && <div className="terminal-grip" role="separator" tabIndex={0}
      aria-orientation="horizontal" aria-label={tr("web.terminal.resize")}
      aria-valuemin={docked ? 20 : 120} aria-valuemax={docked ? 85 : 720}
      aria-valuenow={docked ? Math.round(panel.ratio * 100) : panel.height}
      onPointerDown={startDrag} onKeyDown={onGripKey} onDoubleClick={resetSize} />}
    <header className="terminal-head">
      <div className="terminal-tabs" role="tablist" aria-label={tr("web.terminal.title")}>
        <button type="button" role="tab" aria-selected={tab === AGENT} className={`terminal-tab terminal-tab-name agent${tab === AGENT ? " on" : ""}`}
          onClick={() => setActive(AGENT)}>
          {runningCalls ? <span className="terminal-live" aria-hidden="true" /> : <Icon name="zap" size={12} />}
          <span>{tr("web.terminal.agent")}</span>{calls.length > 0 && <small>{calls.length}</small>}
        </button>
        {shells.shells.map((item) => <ShellTab key={item.terminal_id} title={item.title} running={item.running}
          busy={item.busy} active={tab === item.terminal_id} onSelect={() => setActive(item.terminal_id)}
          onRename={(title) => { shells.rename(item.terminal_id, title).catch(() => undefined); }}
          onClose={() => { closeShell(item).catch(() => undefined); }} />)}
        {shells.available && <button type="button" className="icon-button terminal-add" aria-label={tr("web.terminal.new_shell")}
          title={tr("web.terminal.new_shell")} onClick={() => { newShell().catch(() => undefined); }}><Icon name="plus" size={13} /></button>}
      </div>
      <div className="terminal-controls">
        {panel.canDock && <button type="button" className="icon-button" onClick={panel.switchDock}
          aria-label={tr(docked ? "web.terminal.dock_bottom" : "web.terminal.dock_inspector")}
          title={tr(docked ? "web.terminal.dock_bottom" : "web.terminal.dock_inspector")}>
          <Icon name={docked ? "panelBottom" : "panel"} size={13} /></button>}
        <button type="button" className="icon-button" onClick={panel.toggleMaximized} aria-pressed={panel.maximized}
          aria-label={tr(panel.maximized ? "web.terminal.restore" : "web.terminal.maximize")}
          title={tr(panel.maximized ? "web.terminal.restore" : "web.terminal.maximize")}>
          <Icon name={panel.maximized ? "minimize" : "maximize"} size={13} /></button>
        <button type="button" className="icon-button" onClick={panel.toggleCollapsed} aria-expanded={!panel.collapsed}
          aria-label={tr(panel.collapsed ? "web.terminal.expand" : "web.terminal.collapse")}
          title={tr(panel.collapsed ? "web.terminal.expand" : "web.terminal.collapse")}>
          <Icon name="chevDown" size={13} className={panel.collapsed ? "terminal-chev-up" : ""} /></button>
        <button type="button" className="icon-button terminal-close" onClick={panel.close} aria-label={tr("web.close")}
          title={tr("web.close")}><Icon name="x" size={13} /></button>
      </div>
    </header>
    <div className="terminal-body" hidden={panel.collapsed}>
      {tab === AGENT && <div className="terminal-agent">
        {shells.error && <p className="form-error" role="alert">{shells.error}</p>}
        {shells.available === false && shells.reason && <p className="hint terminal-unavailable">
          {tr("web.terminal.unavailable", { reason: shells.reason })}</p>}
        <AgentCommands calls={calls} onShow={onShow} onFix={onFix}
          onRun={shells.available ? (command) => { runInShell(command).catch(() => undefined); } : undefined} />
      </div>}
      {shells.shells.map((item) => <ShellView key={item.terminal_id} shell={item} active={tab === item.terminal_id}
        input={inputs[item.terminal_id] ?? null} onEnded={(code) => shells.ended(item.terminal_id, code)}
        onBusy={(busy) => shells.setBusy(item.terminal_id, busy)} />)}
    </div>
  </section>;
}

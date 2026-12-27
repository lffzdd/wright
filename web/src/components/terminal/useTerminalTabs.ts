import { useEffect, useEffectEvent, useRef, useState } from "react";
import { useT } from "../../i18n";
import type { InspectorTabsState } from "../inspector/useInspectorTabs";
import { shellIdOf, type TabId } from "../inspector/panelTabs";
import { mayCloseShell } from "./AgentTab";
import type { ShellInput } from "./ShellView";
import { useUserShells } from "./useUserShells";

/** Set while the terminal sits in the side panel. */
export type PanelTerminal = {
  projectId: string | null;
  /** A command typed in one of the shells ended; it may have changed files. */
  onCommandEnd?: () => void;
  /** Moves the terminal under the conversation. */
  onMoveOut: () => void;
};

/** The project's shells as tabs of the side panel, beside a tab for the commands the agent ran. */
export function useTerminalTabs(
  terminal: PanelTerminal | null | undefined, tabs: InspectorTabsState, keepTabsWhenAway = false,
) {
  const tr = useT();
  const shells = useUserShells(terminal?.projectId ?? null);
  const [inputs, setInputs] = useState<Record<string, ShellInput>>({});
  const { setShells } = tabs;
  const here = Boolean(terminal);
  const ready = shells.available !== null;
  const ids = shells.shells.map((shell) => shell.terminal_id).join("\n");
  useEffect(() => {
    if (!here) {
      // Transiently narrowing the window moves the terminal to the bottom without wiping saved side-panel tabs.
      if (!keepTabsWhenAway) setShells(null);
    } else if (ready) setShells(ids ? ids.split("\n") : []);
  }, [here, keepTabsWhenAway, ready, ids, setShells]);

  const busy = shells.shells.some((shell) => shell.busy);
  const wasBusy = useRef(false);
  const commandEnded = useEffectEvent(() => terminal?.onCommandEnd?.());
  useEffect(() => {
    if (wasBusy.current && !busy) commandEnded();
    wasBusy.current = busy;
  }, [busy]);

  const openShell = async () => {
    const shell = await shells.open();
    // The agent's tab is where a failure is explained.
    tabs.show(shell ? `shell:${shell.terminal_id}` : "agent");
    return shell;
  };
  /** The shell looked at last, of those that are still there. */
  const latest = () => {
    const order: TabId[] = [tabs.active, ...(tabs.lower ? [tabs.lower] : []), ...tabs.recent];
    const found = order.map(shellIdOf).find((id) => shells.shells.some((shell) => shell.terminal_id === id));
    return shells.shells.find((shell) => shell.terminal_id === found) ?? shells.shells[0];
  };

  // Asked for before the list of shells has arrived, it waits for it.
  const [wanted, setWanted] = useState(false);
  const showLatest = useEffectEvent(() => {
    const shell = latest();
    if (shell) tabs.show(`shell:${shell.terminal_id}`);
    else if (shells.available) openShell().catch(() => undefined);
    else tabs.show("agent");
  });
  useEffect(() => {
    if (!wanted || !ready) return;
    setWanted(false);
    showLatest();
  }, [wanted, ready]);

  const run = async (command: string) => {
    const last = latest();
    const target = last?.running ? last : await openShell();
    if (!target) return;
    const id = target.terminal_id;
    tabs.show(`shell:${id}`);
    setInputs((map) => ({ ...map, [id]: { text: `${command}\r`, request: (map[id]?.request ?? 0) + 1 } }));
  };
  const closeShell = async (id: string) => {
    const shell = shells.shells.find((item) => item.terminal_id === id);
    if (shell && !await mayCloseShell(shell, tr)) return;
    await shells.close(id);
  };
  return {
    shells, inputs,
    /** The last shell, or a new one when there is none. */
    show: () => setWanted(true),
    open: () => { openShell().catch(() => undefined); },
    run: (command: string) => { run(command).catch(() => undefined); },
    close: (id: string) => { closeShell(id).catch(() => undefined); },
  };
}

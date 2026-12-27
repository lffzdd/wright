import type { ReactNode } from "react";
import { resolvedShortcut, type Shortcut } from "../../app/shortcuts";
import { useT } from "../../i18n";
import type { GitChange, UserTerminal } from "../../types";
import type { useTerminalTabs } from "../terminal/useTerminalTabs";
import type { SidePanels } from "../side/useSidePanels";
import { Icon } from "../ui/Icon";
import type { MenuEntry } from "../ui/Menu";
import { splitPath, sumStats } from "./changeRows";
import type { TabItem } from "./InspectorTabs";
import { Stats } from "./PanelCards";
import { shortPageUrl } from "./localPage";
import { filePathOf, pageUrlOf, shellIdOf, sideIdOf, TAB_ICONS, type InspectorTab, type TabId } from "./panelTabs";
import type { InspectorTabsState } from "./useInspectorTabs";

const nameOf = (path: string) => splitPath(path)[1];

/** The panel's tabs as they are drawn, and what its menus offer. */
export function usePanelTabItems({
  tabs, sides, terminal, onTerminal, onMoveTerminal, filePath, keepFile, uncommitted, changes, shortcuts,
}: {
  tabs: InspectorTabsState;
  sides: SidePanels;
  /** Missing while the terminal sits elsewhere. */
  terminal: ReturnType<typeof useTerminalTabs> | null;
  /** Opens it there. */
  onTerminal?: () => void;
  onMoveTerminal?: () => void;
  /** The file the Files tab shows, until the next one. */
  filePath: string;
  keepFile: (path: string) => void;
  uncommitted: number;
  changes: GitChange[] | null;
  shortcuts?: Partial<Record<Shortcut, string>>;
}) {
  const tr = useT();
  const keys = (name: Shortcut) => <kbd className="kbd">{resolvedShortcut(name, shortcuts)}</kbd>;
  const moveOut: MenuEntry[] = onMoveTerminal
    ? [{ label: tr("web.terminal.dock_bottom"), onSelect: onMoveTerminal }] : [];
  const shellItem = (id: TabId, shell: UserTerminal | undefined): TabItem => ({
    id, icon: "terminal", label: shell?.title ?? tr("web.terminal.title"), menu: moveOut,
    shell: shell && { running: shell.running, busy: shell.busy },
    onRename: shell && ((title) => { terminal?.shells.rename(shell.terminal_id, title).catch(() => undefined); }),
  });
  const filesItem = (): TabItem => (filePath
    ? { id: "files", icon: "folder", label: nameOf(filePath), title: `${tr("web.tab.files")} · ${filePath}`,
      temporary: true, onKeep: () => keepFile(filePath) }
    : { id: "files", icon: "folder", label: tr("web.tab.files") });
  const sideItem = (id: TabId, sideId: string): TabItem => {
    const side = sides.list.find((item) => item.session_id === sideId);
    // A question in it waits there unseen, so its tab says so.
    return { id, icon: "chat", label: side?.title || tr("web.tab.aside"), count: side?.pending_interactions,
      onRename: side && ((title) => sides.rename(sideId, title)),
      onDelete: side && (() => { void sides.remove(sideId); }) };
  };
  const itemOf = (id: TabId): TabItem => {
    const path = filePathOf(id);
    if (path !== null) return { id, icon: "file", label: nameOf(path), title: path };
    const url = pageUrlOf(id);
    if (url !== null) return { id, icon: "globe", label: shortPageUrl(url) || tr("web.tab.page"), title: url };
    const shellId = shellIdOf(id);
    if (shellId !== null) return shellItem(id, terminal?.shells.shells.find((item) => item.terminal_id === shellId));
    const sideId = sideIdOf(id);
    if (sideId !== null) return sideItem(id, sideId);
    if (id === "files") return filesItem();
    const tab = id as InspectorTab;
    return { id, icon: TAB_ICONS[tab], label: tr(`web.tab.${tab}`),
      count: id === "changes" ? uncommitted : undefined, menu: id === "agent" ? moveOut : undefined };
  };
  const listed = changes ?? [];
  const extras: Partial<Record<InspectorTab, ReactNode>> = {
    changes: listed.length > 0 && <Stats {...sumStats(listed)} />,
  };
  const open = (tab: InspectorTab, pick: (id: TabId) => void): MenuEntry => ({
    label: tr(`web.tab.${tab}`), icon: <Icon name={TAB_ICONS[tab]} size={15} />, end: extras[tab],
    onSelect: () => pick(tab),
  });
  const page = (pick: (id: TabId) => void): MenuEntry => ({
    label: tr("web.tab.page"), icon: <Icon name="globe" size={15} />, onSelect: () => pick("page:"),
  });
  const aside = (pick: (id: TabId) => void): MenuEntry => ({
    label: tr("web.tab.aside"), icon: <Icon name="chat" size={15} />, end: keys("aside"),
    onSelect: () => pick(sides.newTab()),
  });
  const here = terminal?.shells.available === false ? undefined : terminal?.open;
  const openTerminal = terminal ? here : onTerminal;
  const add = (): MenuEntry[] => [
    open("changes", tabs.show), open("files", tabs.show),
    ...(openTerminal ? [{
      label: tr("web.terminal.title"), icon: <Icon name="terminal" size={15} />, end: keys("terminal"),
      onSelect: openTerminal,
    }] : []),
    page(tabs.show), aside(tabs.show), "separator",
    ...(terminal ? [open("agent", tabs.show)] : []), open("context", tabs.show), open("permissions", tabs.show),
  ];
  const items = (["task", ...tabs.open] as TabId[]).map(itemOf);
  /** What can go under the current tab: first the tabs that are open, then the rest. */
  const below = (): MenuEntry[] => {
    const rest = (["changes", "files", "context", "permissions"] as const)
      .filter((tab) => !tabs.open.includes(tab)).map((tab) => open(tab, tabs.split));
    rest.splice(rest.length - 2, 0, aside(tabs.split));
    const current = items.filter((item) => item.id !== tabs.active).map((item): MenuEntry => ({
      label: item.label, icon: <Icon name={item.icon} size={15} />, onSelect: () => tabs.split(item.id),
    }));
    return [...current, ...(current.length && rest.length ? ["separator" as const] : []), ...rest];
  };
  return { items, add, below };
}

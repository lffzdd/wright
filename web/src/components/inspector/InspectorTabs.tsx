import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { useT } from "../../i18n";
import { Icon, type IconName } from "../ui/Icon";
import { InlineRename } from "../ui/InlineRename";
import { MenuButton, MenuPopover, type Anchor, type MenuEntry } from "../ui/Menu";
import { panelDomId, type TabId } from "./panelTabs";

export type TabItem = {
  id: TabId;
  label: string;
  icon: IconName;
  /** More than the label says, such as a file's path. */
  title?: string;
  count?: number;
  /** Shows a file only until the next one is opened. */
  temporary?: boolean;
  /** For a shell: whether it still runs, and whether a command runs in it. */
  shell?: { running: boolean; busy: boolean };
  /** What a double click does, when not renaming. */
  onKeep?: () => void;
  onRename?: (title: string) => void;
  /** Entries of its right-click menu, before Close. */
  menu?: MenuEntry[];
};

function TabMark({ item }: { item: TabItem }) {
  if (item.shell?.running) return <span className={`terminal-live${item.shell.busy ? " busy" : ""}`} aria-hidden="true" />;
  return <Icon name={item.icon} size={14} />;
}

function Tab({ item, active, lower, onShow, onClose, onMenu }: {
  item: TabItem; active: boolean; lower: boolean;
  onShow: () => void;
  /** Missing for the overview. */
  onClose?: () => void;
  onMenu: (anchor: Anchor, rename?: () => void) => void;
}) {
  const tr = useT();
  const box = useRef<HTMLDivElement>(null);
  const [renaming, setRenaming] = useState(false);
  useEffect(() => { if (active) box.current?.scrollIntoView?.({ block: "nearest", inline: "nearest" }); }, [active]);
  const rename = item.onRename ? () => setRenaming(true) : undefined;
  const state = `${active ? " on" : ""}${lower ? " lower" : ""}${item.temporary ? " temporary" : ""}`;
  return <div ref={box} className={`panel-tab${state}`} role="presentation"
    onAuxClick={(event) => { if (event.button === 1) onClose?.(); }}
    onContextMenu={(event) => {
      event.preventDefault();
      onMenu({ left: event.clientX, right: event.clientX, top: event.clientY, bottom: event.clientY }, rename);
    }}>
    {renaming ? <InlineRename value={item.label} label={tr("web.terminal.rename")} className="panel-tab-rename"
      onSubmit={(next) => { setRenaming(false); item.onRename?.(next); }} onCancel={() => setRenaming(false)} />
      : <button type="button" role="tab" className="panel-tab-name" data-tab={item.id} aria-selected={active}
        aria-controls={panelDomId(item.id)} tabIndex={active ? 0 : -1} title={item.title ?? item.label}
        onClick={onShow} onDoubleClick={rename ?? item.onKeep}>
        <TabMark item={item} />
        <span className="panel-tab-label">{item.label}</span>
        {Boolean(item.count) && <small className="cnt" data-count={item.id}>{item.count}</small>}
        {item.shell?.busy && <span className="sr-only">{tr("web.terminal.shell_busy")}</span>}
      </button>}
    {onClose && <button type="button" className="panel-tab-close" onClick={onClose} tabIndex={active ? 0 : -1}
      aria-label={tr("web.panel.close_tab", { name: item.label })} title={tr("web.panel.close_tab", { name: item.label })}>
      <Icon name="x" size={11} /></button>}
  </div>;
}

/** Arrow keys walk along the tabs; Enter opens the one with the focus. */
function walkTabs(event: KeyboardEvent<HTMLElement>) {
  const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
  if (!step || !(event.target as HTMLElement).matches('[role="tab"]')) return;
  const tabs = [...event.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]')];
  event.preventDefault();
  tabs[(tabs.indexOf(event.target as HTMLElement) + step + tabs.length) % tabs.length]?.focus();
}

/** The panel's top bar: the open tabs, what else can be opened, the split, and the way out. */
export function InspectorTabs({
  items, active, lower, onShow, onClose, onSplit, add, below, onClosePanel, terminalToggle,
}: {
  /** The overview first. */
  items: TabItem[];
  active: TabId;
  lower: TabId | null;
  onShow: (id: TabId) => void;
  onClose: (id: TabId) => void;
  onSplit: (id: TabId | null) => void;
  /** What the plus offers, and what can go under the current tab. */
  add: () => MenuEntry[];
  below: () => MenuEntry[];
  onClosePanel: () => void;
  terminalToggle?: ReactNode;
}) {
  const tr = useT();
  const [menu, setMenu] = useState<{ item: TabItem; anchor: Anchor; rename?: () => void } | null>(null);
  const closeMenu = useRef(() => setMenu(null)).current;
  const lowerName = items.find((item) => item.id === lower)?.label;
  const menuEntries = ({ item, rename }: NonNullable<typeof menu>): MenuEntry[] => [
    ...(item.menu ?? []),
    ...(rename ? [{ label: tr("web.rename"), onSelect: rename }] : []),
    ...(item.id === lower ? [{ label: tr("web.panel.unsplit"), onSelect: () => onSplit(null) }]
      : [{ label: tr("web.panel.move_below"), onSelect: () => onSplit(item.id), disabled: items.length < 2 }]),
    ...(item.id === "task" ? [] : ["separator" as const, { label: tr("web.close"), onSelect: () => onClose(item.id) }]),
  ];
  const splitLabel = lower ? tr("web.split_close", { name: lowerName ?? "" }) : tr("web.panel.split");
  return <div className="inspector-head">
    <div className="panel-tabs" role="tablist" aria-label={tr("web.inspector")} onKeyDown={walkTabs}
      onWheel={(event) => { if (!event.deltaX) event.currentTarget.scrollLeft += event.deltaY; }}>
      {items.map((item) => <Tab key={item.id} item={item} active={item.id === active} lower={item.id === lower}
        onShow={() => onShow(item.id)} onClose={item.id === "task" ? undefined : () => onClose(item.id)}
        onMenu={(anchor, rename) => setMenu({ item, anchor, rename })} />)}
    </div>
    <MenuButton label={tr("web.panel.add")} title={tr("web.panel.add")} items={add} className="icon-button panel-add">
      <Icon name="plus" size={15} /></MenuButton>
    <div className="inspector-head-actions">
      {lower ? <button type="button" className="icon-button inspector-split-toggle on" onClick={() => onSplit(null)}
        aria-label={splitLabel} title={splitLabel}><Icon name="panelBottom" size={16} /></button>
        : <MenuButton label={splitLabel} title={splitLabel} items={below} header={splitLabel}
          className="icon-button inspector-split-toggle"><Icon name="panelBottom" size={16} /></MenuButton>}
      {terminalToggle}
      <button type="button" className="icon-button" onClick={onClosePanel} aria-label={tr("web.close_inspector")}
        title={tr("web.close_inspector")}><Icon name="x" size={16} /></button>
    </div>
    {menu && <MenuPopover anchor={menu.anchor} items={menuEntries(menu)} onClose={closeMenu} align="start"
      label={menu.item.label} />}
  </div>;
}

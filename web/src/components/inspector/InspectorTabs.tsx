import { autoScrollForElements } from "@atlaskit/pragmatic-drag-and-drop-auto-scroll/element";
import { draggable } from "@atlaskit/pragmatic-drag-and-drop/element/adapter";
import { useEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { useT } from "../../i18n";
import { Icon, type IconName } from "../ui/Icon";
import { InlineRename } from "../ui/InlineRename";
import { MenuButton, MenuPopover, type Anchor, type MenuEntry } from "../ui/Menu";
import type { Side } from "./panelLayout";
import { panelDomId, type TabId } from "./panelTabs";
import { draggedTab, tabData } from "./tabDrag";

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
  /** Deletes what it shows for good, where closing the tab keeps it. */
  onDelete?: () => void;
};

function TabMark({ item }: { item: TabItem }) {
  if (item.shell?.running) return <span className={`terminal-live${item.shell.busy ? " busy" : ""}`} aria-hidden="true" />;
  return <Icon name={item.icon} size={14} />;
}

function Tab({ item, active, onShow, onClose, onMenu }: {
  item: TabItem; active: boolean;
  onShow: () => void;
  /** Missing for the overview. */
  onClose?: () => void;
  onMenu: (anchor: Anchor, rename?: () => void) => void;
}) {
  const tr = useT();
  const box = useRef<HTMLDivElement>(null);
  const [renaming, setRenaming] = useState(false);
  useEffect(() => { if (active) box.current?.scrollIntoView?.({ block: "nearest", inline: "nearest" }); }, [active]);
  const [dragged, setDragged] = useState(false);
  useEffect(() => {
    if (!box.current || renaming) return;
    return draggable({
      element: box.current, getInitialData: () => tabData(item.id),
      onDragStart: () => setDragged(true), onDrop: () => setDragged(false),
    });
  }, [item.id, renaming]);
  const rename = item.onRename ? () => setRenaming(true) : undefined;
  const state = `${active ? " on" : ""}${dragged ? " dragged" : ""}${item.temporary ? " temporary" : ""}`;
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

/** Arrow, Home and End keys walk along the tabs; Enter opens the one with the focus. */
function walkTabs(event: KeyboardEvent<HTMLElement>) {
  if (!(event.target as HTMLElement).matches('[role="tab"]')) return;
  const tabs = [...event.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]')];
  if (!tabs.length) return;
  if (event.key === "Home") { event.preventDefault(); tabs[0]?.focus(); return; }
  if (event.key === "End") { event.preventDefault(); tabs[tabs.length - 1]?.focus(); return; }
  const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
  if (!step) return;
  event.preventDefault();
  tabs[(tabs.indexOf(event.target as HTMLElement) + step + tabs.length) % tabs.length]?.focus();
}

/** The bar over a group: its tabs, what else can be opened there, and on the one at the top right the way out. */
export function InspectorTabs({
  group, items, active, idle = false, open = true, style, onFocus, onShow, onClose, onSplit, add, onClosePanel,
}: {
  group: string;
  items: TabItem[];
  active: TabId;
  /** Another group is the one in use, where what is opened goes. */
  idle?: boolean;
  open?: boolean;
  style: CSSProperties;
  onFocus: () => void;
  onShow: (id: TabId) => void;
  onClose: (id: TabId) => void;
  /** Puts a tab beside the others, in a group of its own. */
  onSplit: (id: TabId, side: Side) => void;
  /** What the plus offers. */
  add: () => MenuEntry[];
  onClosePanel?: () => void;
}) {
  const tr = useT();
  const stripRef = useRef<HTMLDivElement>(null);
  const restoreTabFocus = useRef(false);
  const [overflow, setOverflow] = useState({ left: false, right: false });
  const [menu, setMenu] = useState<{ item: TabItem; anchor: Anchor; rename?: () => void } | null>(null);
  const closeMenu = useRef(() => setMenu(null)).current;
  const syncOverflow = () => {
    const strip = stripRef.current;
    if (!strip) return;
    const left = strip.scrollLeft > 2;
    const right = strip.scrollWidth - strip.clientWidth - strip.scrollLeft > 2;
    setOverflow((current) => current.left === left && current.right === right ? current : { left, right });
  };
  // A tab grows when what it shows gets its title.
  const labels = items.map((item) => item.label).join("\n");
  useEffect(() => {
    const strip = stripRef.current;
    if (!strip) return;
    const keepActiveVisible = () => {
      syncOverflow();
      if (!open) return;
      const current = strip.querySelector<HTMLElement>(".panel-tab.on");
      current?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
    };
    keepActiveVisible();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(keepActiveVisible);
    observer.observe(strip);
    return () => observer.disconnect();
  }, [active, open, labels]);
  useEffect(() => {
    if (!stripRef.current) return;
    return autoScrollForElements({
      element: stripRef.current, canScroll: ({ source }) => draggedTab(source.data) !== null,
    });
  }, []);
  useEffect(() => {
    if (!restoreTabFocus.current) return;
    restoreTabFocus.current = false;
    stripRef.current?.querySelector<HTMLElement>('.panel-tab.on [role="tab"]')?.focus();
  }, [active, items.length]);
  const closeWithFocus = (id: TabId) => {
    if (id === active && stripRef.current?.contains(document.activeElement)) restoreTabFocus.current = true;
    onClose(id);
  };
  const splitTo = (id: TabId, side: Side): MenuEntry => ({
    label: tr(`web.panel.split_${side}`), onSelect: () => onSplit(id, side), disabled: items.length < 2,
  });
  const menuEntries = ({ item, rename }: NonNullable<typeof menu>): MenuEntry[] => [
    ...(item.menu ?? []),
    ...(rename ? [{ label: tr("web.rename"), onSelect: rename }] : []),
    splitTo(item.id, "right"), splitTo(item.id, "bottom"),
    ...(item.id === "task" ? [] : ["separator" as const, { label: tr("web.close"), onSelect: () => closeWithFocus(item.id) }]),
    ...(item.onDelete ? [{ label: tr("web.delete_session"), danger: true, onSelect: item.onDelete }] : []),
  ];
  return <div className="inspector-head" data-group={group} data-idle={idle || undefined} style={style}
    onPointerDownCapture={onFocus} onFocusCapture={onFocus}>
    <div ref={stripRef} className="panel-tabs" role="tablist" aria-label={tr("web.inspector")}
      data-overflow-left={overflow.left || undefined} data-overflow-right={overflow.right || undefined}
      onScroll={syncOverflow} onKeyDown={walkTabs}
      onWheel={(event) => { if (!event.deltaX) event.currentTarget.scrollLeft += event.deltaY; }}>
      {items.map((item) => <Tab key={item.id} item={item} active={item.id === active}
        onShow={() => onShow(item.id)} onClose={item.id === "task" ? undefined : () => closeWithFocus(item.id)}
        onMenu={(anchor, rename) => setMenu({ item, anchor, rename })} />)}
    </div>
    <MenuButton label={tr("web.panel.add")} tip={tr("web.panel.add")} tipPos="bottom" items={add}
      className="icon-button panel-add">
      <Icon name="plus" size={15} /></MenuButton>
    {onClosePanel && <div className="inspector-head-actions">
      <button type="button" className="icon-button" onClick={onClosePanel} aria-label={tr("web.close_inspector")}
        data-tip={tr("web.close_inspector")} data-tip-pos="bottom"><Icon name="x" size={16} /></button>
    </div>}
    {menu && <MenuPopover anchor={menu.anchor} items={menuEntries(menu)} onClose={closeMenu} align="start"
      label={menu.item.label} />}
  </div>;
}

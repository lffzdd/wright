import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from "react";
import { useT } from "../../i18n";
import { Icon, type IconName } from "../ui/Icon";

export type InspectorTab = "task" | "files" | "changes" | "permissions" | "context";

export const INSPECTOR_TABS: InspectorTab[] = ["task", "changes", "files", "context", "permissions"];

export const TAB_ICONS: Record<InspectorTab, IconName> = {
  task: "list",
  changes: "diff",
  files: "folder",
  context: "book",
  permissions: "shield",
};

type Props = {
  tab: InspectorTab;
  onTab: (tab: InspectorTab) => void;
  counts: Partial<Record<InspectorTab, number>>;
  pending: number;
  splitWith?: InspectorTab;
  split: boolean;
  onSplit: () => void;
  onClose: () => void;
  terminalToggle?: ReactNode;
};

/**
 * The tab strip and its actions. Labels stay on every tab until they cannot all fit;
 * the split control keeps a slot when hidden, so that width does not depend on the selected tab.
 */
export function InspectorTabs({
  tab, onTab, counts, pending, splitWith, split, onSplit, onClose, terminalToggle,
}: Props) {
  const tabs = INSPECTOR_TABS;
  const tr = useT();
  const splitLabel = splitWith
    ? tr(split ? "web.split_close" : "web.split_open", { name: tr(`web.tab.${splitWith}`) })
    : "";
  const tablistRef = useRef<HTMLDivElement>(null);
  const [compactTabs, setCompactTabs] = useState(false);
  const fullTabsWidth = useRef(0);
  useEffect(() => { setCompactTabs(false); }, [tr]);
  const changeCount = counts.changes ?? 0;
  const filesCount = counts.files ?? 0;
  useLayoutEffect(() => {
    const list = tablistRef.current;
    if (!list) return;
    const measure = () => {
      if (!compactTabs) {
        if (list.scrollWidth > list.clientWidth + 1) { fullTabsWidth.current = list.scrollWidth; setCompactTabs(true); }
      } else if (list.clientWidth >= fullTabsWidth.current) setCompactTabs(false);
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(list);
    return () => observer.disconnect();
  }, [compactTabs, changeCount, filesCount]);

  const onTabKey = (event: ReactKeyboardEvent<HTMLButtonElement>, index: number) => {
    const last = tabs.length - 1;
    const moves: Record<string, number> = {
      ArrowRight: index === last ? 0 : index + 1,
      ArrowLeft: index === 0 ? last : index - 1,
      Home: 0,
      End: last,
    };
    const next = moves[event.key];
    if (next === undefined) return;
    event.preventDefault(); onTab(tabs[next]);
    const button = tablistRef.current?.querySelector<HTMLButtonElement>(`#inspector-tab-${tabs[next]}`);
    button?.focus(); button?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  };

  return (
    <div className="inspector-tabs in-tabs">
      <div className="inspector-tablist" role="tablist" aria-label={tr("web.inspector")} ref={tablistRef}>
        {/* Tabs switch on press, as editor tabs do; click still covers keyboard and assistive activation. */}
        {tabs.map((item, index) => {
          const waiting = item === "permissions" && pending > 0;
          const count = counts[item] ?? 0;
          const active = tab === item;
          const hideLabel = compactTabs && !active;
          const className = `in-tab${active ? " on" : ""}${compactTabs ? " is-compact" : ""}${waiting ? " pending-tab" : ""}`;
          return <button key={item} id={`inspector-tab-${item}`} aria-controls={`inspector-panel-${item}`}
            tabIndex={active ? 0 : -1} className={className} role="tab" aria-selected={active}
            onMouseDown={(event) => { if (event.button === 0) onTab(item); }} onClick={() => onTab(item)}
            onKeyDown={(event) => onTabKey(event, index)} title={tr(`web.tab.${item}`)}>
            <Icon name={TAB_ICONS[item]} size={15} className="tab-ico" />
            <span className={`tab-label${hideLabel ? " sr-only" : ""}`}>{tr(`web.tab.${item}`)}</span>
            {count > 0 && <small className="cnt">{count}</small>}
            {waiting && <span className="tab-alert" aria-hidden="true" />}
          </button>;
        })}
      </div>
      <div className="inspector-tab-actions">
        {splitWith
          ? <button type="button" className={`icon-button inspector-split-toggle${split ? " on" : ""}`} aria-pressed={split}
            onClick={onSplit} aria-label={splitLabel} title={splitLabel}>
            <Icon name="panelBottom" size={16} />
          </button>
          : <span className="inspector-split-slot" aria-hidden="true" />}
        {terminalToggle}
        <button type="button" className="icon-button" onClick={onClose} aria-label={tr("web.close_inspector")} title={tr("web.close_inspector")}><Icon name="x" size={16} /></button>
      </div>
    </div>
  );
}

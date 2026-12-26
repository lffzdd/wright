import { CaretLeft } from "@phosphor-icons/react";
import type { ReactNode } from "react";
import { useT } from "../../i18n";
import { Icon, type IconName } from "../ui/Icon";

/** "task" is the home of the panel, a stack of cards; the others are what a card opens. */
export type InspectorTab = "task" | "files" | "changes" | "permissions" | "context" | "aside";

export const TAB_ICONS: Record<InspectorTab, IconName> = {
  task: "list",
  changes: "diff",
  files: "folder",
  context: "gauge",
  permissions: "shield",
  aside: "chat",
};

/** The panel's top bar: what is shown, the way back to the cards, and the panel's own buttons. */
export function InspectorHead({
  tab, count, onBack, onSwitch, partnerCount = 0, splitWith, split, onSplit, onClose, terminalToggle,
}: {
  tab: InspectorTab;
  count: number;
  onBack: () => void;
  /** Goes straight to the panel this one pairs with, `splitWith`. */
  onSwitch: (tab: InspectorTab) => void;
  partnerCount?: number;
  splitWith?: InspectorTab;
  split: boolean;
  onSplit: () => void;
  onClose: () => void;
  terminalToggle?: ReactNode;
}) {
  const tr = useT();
  const splitLabel = splitWith
    ? tr(split ? "web.split_close" : "web.split_open", { name: tr(`web.tab.${splitWith}`) })
    : "";
  const backLabel = tr("web.inspector_back");
  return <div className="inspector-head">
    {tab !== "task" && <button type="button" className="icon-button" onClick={onBack} aria-label={backLabel}
      title={backLabel}><CaretLeft size={16} aria-hidden="true" /></button>}
    <h2>{tr(`web.tab.${tab}`)}</h2>
    {count > 0 && <small className="cnt" data-count={tab}>{count}</small>}
    {splitWith && !split && <button type="button" className="text-button inspector-switch"
      onClick={() => onSwitch(splitWith)}
      aria-label={tr("web.inspector_switch", { name: tr(`web.tab.${splitWith}`) })}>
      {tr(`web.tab.${splitWith}`)}{partnerCount > 0 && <small>{partnerCount}</small>}</button>}
    <div className="inspector-head-actions">
      {splitWith && <button type="button" className={`icon-button inspector-split-toggle${split ? " on" : ""}`}
        aria-pressed={split} onClick={onSplit} aria-label={splitLabel} title={splitLabel}>
        <Icon name="panelBottom" size={16} />
      </button>}
      {terminalToggle}
      <button type="button" className="icon-button" onClick={onClose} aria-label={tr("web.close_inspector")}
        title={tr("web.close_inspector")}><Icon name="x" size={16} /></button>
    </div>
  </div>;
}

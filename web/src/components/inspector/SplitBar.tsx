import type { PointerEvent as ReactPointerEvent } from "react";
import { useT } from "../../i18n";
import { Icon } from "../ui/Icon";
import { TAB_ICONS, type InspectorTab } from "./InspectorTabs";

export const SPLIT_PARTNER: Partial<Record<InspectorTab, InspectorTab>> = { files: "changes", changes: "files" };
export const SPLIT_MIN = 0.2;
export const SPLIT_DEFAULT = 0.55;
export const clampSplit = (value: number) => Math.min(1 - SPLIT_MIN, Math.max(SPLIT_MIN, value));
const SPLIT_STEP: Record<string, number> = { ArrowUp: -0.05, ArrowDown: 0.05 };

/** The bar between split panes: drag or arrow keys resize, the title focuses the lower pane. */
export function SplitBar({ tab, count, ratio, onResize, onDrag, onFocus, onClose }: {
  tab: InspectorTab;
  count: number;
  ratio: number;
  onResize: (ratio: number | ((current: number) => number)) => void;
  onDrag: (event: ReactPointerEvent<HTMLElement>) => void;
  onFocus: () => void;
  onClose: () => void;
}) {
  const tr = useT();
  const name = tr(`web.tab.${tab}`);
  return <div className="inspector-split-bar" style={{ order: 2 }}>
    <div className="inspector-split-grip" role="separator" aria-orientation="horizontal" aria-label={tr("web.split_resize")}
      tabIndex={0} aria-valuemin={SPLIT_MIN * 100} aria-valuemax={(1 - SPLIT_MIN) * 100}
      aria-valuenow={Math.round(ratio * 100)} onPointerDown={onDrag} onDoubleClick={() => onResize(SPLIT_DEFAULT)}
      onKeyDown={(event) => {
        const step = SPLIT_STEP[event.key];
        if (step === undefined) return;
        event.preventDefault(); onResize((value) => clampSplit(value + step));
      }} />
    <button type="button" className="inspector-split-title" onClick={onFocus} title={tr("web.split_focus", { name })}>
      <Icon name={TAB_ICONS[tab]} size={13} /><span>{name}</span>{count > 0 && <small className="cnt">{count}</small>}
    </button>
    <button type="button" className="icon-button inspector-split-close" onClick={onClose}
      aria-label={tr("web.split_close", { name })} title={tr("web.split_close", { name })}><Icon name="x" size={13} /></button>
  </div>;
}

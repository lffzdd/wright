import { useT } from "../../i18n";
import { clampInspectorWidth, defaultInspectorWidth, INSPECTOR_WIDTH_MAX, INSPECTOR_WIDTH_MIN } from "./inspectorWidth";
import { ResizeHandle } from "../ui/ResizeHandle";

export function InspectorResizeHandle({
  width,
  max,
  onWidthChange,
  onCommit,
}: {
  width: number;
  /** What a review may take, which is more than the panel's usual limit. */
  max?: number;
  onWidthChange: (width: number) => void;
  onCommit: (width: number) => void;
}) {
  const tr = useT();
  return <ResizeHandle
    width={width}
    min={INSPECTOR_WIDTH_MIN}
    max={max ?? INSPECTOR_WIDTH_MAX}
    edge="start"
    className="inspector-resize-handle"
    resizingClass="inspector-resizing"
    label={tr("web.resize_inspector")}
    hint={tr("web.resize_inspector_hint")}
    clamp={(next) => max === undefined ? clampInspectorWidth(next)
      : Math.min(max, Math.max(INSPECTOR_WIDTH_MIN, Math.round(next)))}
    reset={() => max === undefined ? defaultInspectorWidth() : Math.round(window.innerWidth / 2)}
    onWidthChange={onWidthChange}
    onCommit={onCommit}
  />;
}

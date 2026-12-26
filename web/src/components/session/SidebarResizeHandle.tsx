import { useT } from "../../i18n";
import { ResizeHandle } from "../ui/ResizeHandle";
import { clampSidebarWidth, SIDEBAR_WIDTH_DEFAULT, SIDEBAR_WIDTH_MAX, SIDEBAR_WIDTH_MIN } from "./sidebarWidth";

export function SidebarResizeHandle({ width, onWidthChange, onCommit }: {
  width: number;
  onWidthChange: (width: number) => void;
  onCommit: (width: number) => void;
}) {
  const tr = useT();
  return <ResizeHandle
    width={width}
    min={SIDEBAR_WIDTH_MIN}
    max={SIDEBAR_WIDTH_MAX}
    edge="end"
    className="sidebar-resize-handle"
    resizingClass="sidebar-resizing"
    label={tr("web.resize_sessions")}
    hint={tr("web.resize_inspector_hint")}
    clamp={(next) => clampSidebarWidth(next)}
    reset={() => SIDEBAR_WIDTH_DEFAULT}
    onWidthChange={onWidthChange}
    onCommit={onCommit}
  />;
}

import { combine } from "@atlaskit/pragmatic-drag-and-drop/combine";
import { dropTargetForElements, monitorForElements } from "@atlaskit/pragmatic-drag-and-drop/element/adapter";
import {
  useEffect, useEffectEvent, useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent,
  type RefObject,
} from "react";
import { useT } from "../../i18n";
import { followPointer } from "../ui/pointerDrag";
import { clampSplit, placeNodes, sideAt, SPLIT_DEFAULT, SPLIT_MIN, type Rect, type Side, type Split } from "./panelLayout";
import { canMoveTab, type PanelTabs, type TabId, type TabPlace } from "./panelTabs";
import { draggedTab } from "./tabDrag";

const SPLIT_STEP: Record<string, number> = { ArrowUp: -0.05, ArrowLeft: -0.05, ArrowDown: 0.05, ArrowRight: 0.05 };
const percent = (share: number) => `${share * 100}%`;

/** The bar between two groups: drag it, or use the arrow keys; a double click makes them equal. */
function SplitBar({ split, rect, panes, onResize }: {
  split: Split<TabId>; rect: Rect; panes: RefObject<HTMLElement | null>;
  onResize: (split: string, ratio: number) => void;
}) {
  const tr = useT();
  const drop = useRef<(() => void) | null>(null);
  useEffect(() => () => { drop.current?.(); }, []);
  const row = split.dir === "row";
  const start = (event: ReactPointerEvent) => {
    const box = panes.current?.getBoundingClientRect();
    if (!box || event.button !== 0) return;
    event.preventDefault();
    drop.current?.();
    drop.current = followPointer(`panel-resizing-${split.dir}`, ({ clientX, clientY }) => onResize(split.id, row
      ? (clientX - box.left - box.width * rect.x) / (box.width * rect.w)
      : (clientY - box.top - box.height * rect.y) / (box.height * rect.h)));
  };
  const place = {
    "--split-left": percent(row ? rect.x + rect.w * split.ratio : rect.x),
    "--split-top": percent(row ? rect.y : rect.y + rect.h * split.ratio),
    "--split-length": percent(row ? rect.h : rect.w),
  } as CSSProperties;
  return <div className={`panel-split ${split.dir}`} style={place} role="separator" tabIndex={0}
    aria-orientation={row ? "vertical" : "horizontal"} aria-label={tr("web.split_resize")}
    aria-valuemin={SPLIT_MIN * 100} aria-valuemax={(1 - SPLIT_MIN) * 100} aria-valuenow={Math.round(split.ratio * 100)}
    onPointerDown={start} onDoubleClick={() => onResize(split.id, SPLIT_DEFAULT)}
    onKeyDown={(event) => {
      const step = SPLIT_STEP[event.key];
      if (!step) return;
      event.preventDefault();
      onResize(split.id, clampSplit(split.ratio + step));
    }} />;
}

/** Where the dragged tab would go, and the box or line that shows it, in pixels of the panel. */
type Hint = { place: TabPlace; line: boolean; style: CSSProperties };

const HALVES: Record<Side, [number, number, number, number]> = {
  left: [0, 0, 0.5, 1], right: [0.5, 0, 0.5, 1], top: [0, 0, 1, 0.5], bottom: [0, 0.5, 1, 0.5],
};

function hintAt(panes: HTMLElement, layout: PanelTabs, id: TabId, x: number, y: number): Hint | null {
  const box = panes.getBoundingClientRect();
  const across = (x - box.left) / box.width;
  const down = (y - box.top) / box.height;
  const found = placeNodes(layout.root).groups.find(({ rect }) => across >= rect.x && across <= rect.x + rect.w
    && down >= rect.y && down <= rect.y + rect.h);
  const head = found && panes.querySelector<HTMLElement>(`.inspector-head[data-group="${found.group.id}"]`);
  if (!found || !head) return null;
  const { group, rect } = found;
  const strip = head.getBoundingClientRect();
  if (y <= strip.bottom) {
    const boxes = [...head.querySelectorAll(".panel-tab")].map((tab) => tab.getBoundingClientRect());
    const at = boxes.filter((tab) => tab.left + tab.width / 2 < x).length;
    const index = group.tabs[0] === "task" ? Math.max(1, at) : at;
    const edge = index < boxes.length ? boxes[index].left - 1 : boxes[boxes.length - 1].right + 1;
    return { place: { group: group.id, index }, line: true,
      style: { left: edge - box.left, top: strip.top - box.top + 8, height: strip.height - 16 } };
  }
  const body = { left: box.width * rect.x, top: strip.bottom - box.top, width: box.width * rect.w,
    height: box.height * (rect.y + rect.h) - (strip.bottom - box.top) };
  const side = sideAt(x - box.left, y - box.top, body);
  // In the middle it joins the group, unless it is one of its tabs already.
  if (!side && group.tabs.includes(id)) return null;
  const [left, top, width, height] = side ? HALVES[side] : [0, 0, 1, 1];
  return {
    place: side ? { group: group.id, side } : { group: group.id, index: group.tabs.length }, line: false,
    style: { left: body.left + body.width * left, top: body.top + body.height * top, width: body.width * width,
      height: body.height * height },
  };
}

/** What lies over the panes: the bars between groups, and where a tab being dragged would go. */
export function PanelDocking({ panes, layout, onMove, onResize }: {
  panes: RefObject<HTMLElement | null>;
  layout: PanelTabs;
  onMove: (id: TabId, place: TabPlace) => void;
  onResize: (split: string, ratio: number) => void;
}) {
  const [hint, setHint] = useState<Hint | null>(null);
  const find = useEffectEvent((data: Record<string | symbol, unknown>, x: number, y: number) => {
    const id = draggedTab(data);
    const next = id && panes.current && hintAt(panes.current, layout, id, x, y);
    return next && id && canMoveTab(layout, id, next.place) ? next : null;
  });
  const move = useEffectEvent(onMove);
  useEffect(() => {
    const element = panes.current;
    if (!element) return;
    const over = document.body.dataset;
    const mine = ({ source }: { source: { data: Record<string | symbol, unknown> } }) => (
      draggedTab(source.data) !== null);
    const stop = combine(
      dropTargetForElements({
        element, canDrop: mine, getDropEffect: () => "move",
        onDrag: ({ source, location: { current: { input } } }) => {
          setHint(find(source.data, input.clientX, input.clientY));
        },
        onDragLeave: () => setHint(null),
        onDrop: ({ source, location: { current: { input } } }) => {
          const id = draggedTab(source.data);
          const target = find(source.data, input.clientX, input.clientY);
          if (id && target) move(id, target.place);
        },
      }),
      monitorForElements({
        // A page in a frame would keep the pointer to itself.
        canMonitor: mine, onDragStart: () => { over.dragging = ""; },
        onDrop: () => { delete over.dragging; setHint(null); },
      }),
    );
    return () => { stop(); delete over.dragging; };
  }, [panes]);
  return <>
    {placeNodes(layout.root).splits.map(({ split, rect }) => <SplitBar key={split.id} split={split} rect={rect}
      panes={panes} onResize={onResize} />)}
    {hint && <div className={hint.line ? "panel-drop-line" : "panel-drop"} style={hint.style} aria-hidden="true" />}
  </>;
}

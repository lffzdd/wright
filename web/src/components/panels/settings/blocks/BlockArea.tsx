import { Fragment, type ReactNode } from "react";
import type { Bench } from "./bench";
import { BlockRow } from "./BlockRow";
import { BoardFrame } from "./BoardFrame";
import { GroupFrame } from "./GroupFrame";
import { shownIn, takesPlace, type Area, type Shown } from "./layout";

/** The blocks that are on, or all of them, column by column. */
export function BlockArea({ area, label, bench, children }: {
  area: Area; label: string; bench: Bench;
  /** Above the columns. */
  children?: ReactNode;
}) {
  const { view, columns, drag } = bench;
  const spot = drag?.spot?.area === area ? drag.spot : null;
  const settles = drag && spot && !spot.into && takesPlace(drag, spot);
  const slot = (column: number) => settles && spot.column === column
    && <div className="brick-slot" aria-hidden="true" />;
  const item = ({ kind, ids, place }: Shown) => {
    if (kind === "group" && area === "board") return <BoardFrame place={place} bench={bench} />;
    if (kind === "group") return <GroupFrame place={place} bench={bench} />;
    const block = view.blocks.find(({ id }) => id === ids[0]);
    return block && <BlockRow block={block} hand={{ kind, ids, from: area }} bench={bench} />;
  };
  // Only what is off can be turned on there.
  const awaits = area === "board" && drag?.from === "tray" && drag.ids.some((id) => !view.on.includes(id));
  return <div className={`block-area ${area}${awaits ? " awaits" : ""}${spot ? " over" : ""}`} role="group" aria-label={label} data-area={area}>
    {children}
    <div className="block-columns">
      {shownIn(area, columns, view.on).map((shown, column) => {
        const before = spot?.before && shown.some(({ ids }) => ids.includes(spot.before ?? "")) ? spot.before : undefined;
        return <div key={`${area}-${String(column)}`} className="block-column" data-column={column}>
          {shown.map((one) => <Fragment key={one.ids[0]}>
            {before && one.ids.includes(before) && slot(column)}
            {item(one)}
          </Fragment>)}
          {!before && slot(column)}
        </div>;
      })}
    </div>
  </div>;
}

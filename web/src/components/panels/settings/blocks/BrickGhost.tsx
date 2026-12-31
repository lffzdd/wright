import type { CSSProperties } from "react";
import { Stack } from "@phosphor-icons/react";
import { useBrickWords, useBrickWork } from "../../../works/workBricks";
import { WorkIcon } from "../../../works/WorkIcon";
import { BlockIcon } from "./BlockIcon";
import { placeOf, type Columns } from "./layout";
import type { Drag } from "./useBrickDrag";
import { useGroupName } from "./useGroupName";

/** What is in the hand. */
export function BrickGhost({ drag, columns, kind }: { drag: Drag; columns: Columns; kind?: string }) {
  const [id] = drag.ids;
  const words = useBrickWords();
  const named = useGroupName();
  const fitted = useBrickWork(id);
  const place = drag.kind === "group" ? placeOf(columns, id) : undefined;
  const icon = place ? <Stack size={15} aria-hidden="true" /> : <BlockIcon id={id} size={15} />;
  return <div className="brick-ghost" aria-hidden="true"
    style={{ "--drag-x": `${drag.x}px`, "--drag-y": `${drag.y}px` } as CSSProperties}>
    <div className="block-card on" data-group={place ? undefined : kind}>
      {fitted ? <WorkIcon work={fitted.work} /> : <span className="block-tile">{icon}</span>}
      <span>{place ? named(place) : words(id).name}</span>
    </div>
  </div>;
}

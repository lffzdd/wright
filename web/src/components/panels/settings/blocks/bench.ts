import type { PointerEvent } from "react";
import type { BlocksView } from "../../../../types";
import type { Place } from "../entries";
import type { Columns, Hand } from "./layout";
import type { BlocksState } from "./useBlocks";
import type { Drag } from "./useBrickDrag";

/** What the two areas, the groups and the blocks share. */
export type Bench = {
  blocks: BlocksState;
  view: BlocksView;
  columns: Columns;
  disabled: boolean;
  /** The block under the pointer, or with its details open. */
  lit: string;
  /** The ones that were just dropped. */
  fresh: string[];
  drag: Drag | null;
  /** What is in the hand would be turned on above. */
  rises: boolean;
  toggle: (ids: string[], on: boolean) => void;
  open: (id: string) => void;
  point: (id: string) => void;
  grab: (hand: Hand, event: PointerEvent) => void;
  arrange: (columns: Columns) => void;
  openSection: (section: Place) => void;
};

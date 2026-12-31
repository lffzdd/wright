import type { BlockPlace, BlocksView } from "../../../../types";

/** The board above shows what is on. The tray below has every block, on or off, always in the same place. */
export type Area = "board" | "tray";

export type Columns = BlockPlace[][];

/** What stands in a column of one area. */
export type Shown = { kind: "group" | "single"; ids: string[]; place: BlockPlace };

/** What is in the hand: a whole place, one block out of the frame of a group, or another preset. */
export type Hand = { kind: Shown["kind"] | "inside" | "work"; ids: string[]; from: Area };

export type Spot = {
  area: Area;
  column: number;
  /** The block it goes in front of; at the end without one. */
  before?: string;
  /** A block that it comes into one group with. */
  into?: string;
};

export type Arrangement = { on: string[]; columns: Columns };

export const columnsOf = (view: BlocksView): Columns => view.layout ?? [];

export const placeOf = (columns: Columns, id: string) => columns.flat().find(({ blocks }) => blocks.includes(id));

export const isGroup = ({ blocks }: BlockPlace) => blocks.length > 1;

/** What each column has in an area. A group is on the board as soon as any of it is on. */
export function shownIn(area: Area, columns: Columns, on: readonly string[]): Shown[][] {
  return columns.map((places) => places
    .filter(({ blocks }) => area === "tray" || blocks.some((id) => on.includes(id)))
    .map((place) => ({ kind: isGroup(place) ? "group" : "single", ids: place.blocks, place })));
}

/** One block is no group, and needs no name. */
const settled = (columns: Columns): Columns => columns.map((places) => places
  .filter(({ blocks }) => blocks.length)
  .map((place) => isGroup(place) ? place : { ...place, name: "" }));

const without = (columns: Columns, ids: readonly string[]): Columns => columns.map((places) => places.map(
  (place) => ({ ...place, blocks: place.blocks.filter((id) => !ids.includes(id)) })));

/** In front of the one that is found, or else at the end. */
function inserted<T>(items: readonly T[], added: readonly T[], found: (item: T) => boolean): T[] {
  const at = items.findIndex(found);
  return at < 0 ? [...items, ...added] : [...items.slice(0, at), ...added, ...items.slice(at)];
}

/** The blocks in the group of another one, or in a new group with it. */
export function joined(columns: Columns, ids: readonly string[], other: string, before?: string): Columns {
  return settled(without(columns, ids).map((places) => places.map((place) => place.blocks.includes(other)
    ? { ...place, blocks: inserted(place.blocks, ids, (id) => id === before) } : place)));
}

function moved(columns: Columns, place: BlockPlace, { column, before }: Pick<Spot, "column" | "before">): Columns {
  const rest = without(columns, place.blocks);
  return settled(rest.map((places, index) => index === column
    ? inserted(places, [place], ({ blocks }) => before !== undefined && blocks.includes(before)) : places));
}

/** Out of its group, and right below it. */
export function alone(columns: Columns, id: string): Columns {
  const column = columns.findIndex((places) => places.some(({ blocks }) => blocks.includes(id)));
  const next = columns[column]?.[columns[column].findIndex(({ blocks }) => blocks.includes(id)) + 1];
  return moved(columns, { name: "", blocks: [id] }, { column, before: next?.blocks[0] });
}

/** Whether what is in the hand gets another place there. From one area to the other it only goes on or off. */
export function takesPlace({ kind, from }: Hand, { area }: Spot): boolean {
  return kind !== "work" && from === "tray" && area === "tray";
}

/** What is on, and where everything stands, after the drop. `ready` are the blocks that can be on. */
export function dropped(
  { on, columns }: Arrangement, hand: Hand, spot: Spot, ready: readonly string[],
): Arrangement {
  const { ids } = hand;
  if (hand.from !== spot.area) {
    if (spot.area === "tray") return { on: on.filter((id) => !ids.includes(id)), columns };
    const added = ids.filter((id) => ready.includes(id) && !on.includes(id));
    return { on: added.length ? [...on, ...added] : on, columns };
  }
  if (!takesPlace(hand, spot)) return { on, columns };
  if (spot.into) return { on, columns: joined(columns, ids, spot.into, spot.before) };
  const whole = hand.kind === "group" ? placeOf(columns, ids[0]) : undefined;
  return { on, columns: moved(columns, whole ?? { name: "", blocks: ids }, spot) };
}

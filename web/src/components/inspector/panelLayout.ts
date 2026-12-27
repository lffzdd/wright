/**
 * How the panel is divided: groups of tabs, side by side or one above the other, as in an editor.
 * A tree of plain values; every function returns a new one.
 */
export type Side = "left" | "right" | "top" | "bottom";
export type Group<Id extends string> = { id: string; tabs: Id[]; active: Id };
export type Split<Id extends string> = {
  id: string; dir: "row" | "column";
  /** The share of the first child. */
  ratio: number;
  children: [LayoutNode<Id>, LayoutNode<Id>];
};
export type LayoutNode<Id extends string> = Group<Id> | Split<Id>;

/** Where something sits, in shares of the panel. */
export type Rect = { x: number; y: number; w: number; h: number };

export const SPLIT_MIN = 0.2;
export const SPLIT_DEFAULT = 0.5;
export const clampSplit = (value: number) => Math.min(1 - SPLIT_MIN, Math.max(SPLIT_MIN, value));

export const isSplit = <Id extends string>(node: LayoutNode<Id>): node is Split<Id> => "children" in node;

export function groupsOf<Id extends string>(node: LayoutNode<Id>): Array<Group<Id>> {
  return isSplit(node) ? node.children.flatMap(groupsOf) : [node];
}

/** An id that is not in use yet. */
export function freshId<Id extends string>(root: LayoutNode<Id>, prefix: "g" | "s"): string {
  const used = new Set<string>();
  const visit = (node: LayoutNode<Id>) => { used.add(node.id); if (isSplit(node)) node.children.forEach(visit); };
  visit(root);
  let n = 1;
  while (used.has(`${prefix}${n}`)) n += 1;
  return `${prefix}${n}`;
}

/** Changes one node; null takes it away, and what was beside it gets its room. */
export function changeNode<Id extends string>(
  node: LayoutNode<Id>, id: string, change: (node: LayoutNode<Id>) => LayoutNode<Id> | null,
): LayoutNode<Id> | null {
  if (node.id === id) return change(node);
  if (!isSplit(node)) return node;
  const [first, second] = node.children.map((child) => changeNode(child, id, change));
  if (!first || !second) return first ?? second;
  return first === node.children[0] && second === node.children[1] ? node : { ...node, children: [first, second] };
}

/** Puts a group on one side of another, which gives up half its room. */
export function splitGroup<Id extends string>(
  root: LayoutNode<Id>, targetId: string, side: Side, added: Group<Id>,
): LayoutNode<Id> {
  const id = freshId(root, "s");
  const before = side === "left" || side === "top";
  return changeNode(root, targetId, (target) => ({
    id, dir: side === "left" || side === "right" ? "row" : "column", ratio: SPLIT_DEFAULT,
    children: before ? [added, target] : [target, added],
  })) ?? root;
}

export type Placed<Id extends string> = {
  groups: Array<{ group: Group<Id>; rect: Rect }>;
  /** `rect` is the room both children share. */
  splits: Array<{ split: Split<Id>; rect: Rect }>;
};

export function placeNodes<Id extends string>(
  node: LayoutNode<Id>, rect: Rect = { x: 0, y: 0, w: 1, h: 1 },
): Placed<Id> {
  if (!isSplit(node)) return { groups: [{ group: node, rect }], splits: [] };
  const { dir, ratio, children: [first, second] } = node;
  const row = dir === "row";
  const a = placeNodes(first, row ? { ...rect, w: rect.w * ratio } : { ...rect, h: rect.h * ratio });
  const b = placeNodes(second, row ? { ...rect, x: rect.x + rect.w * ratio, w: rect.w * (1 - ratio) }
    : { ...rect, y: rect.y + rect.h * ratio, h: rect.h * (1 - ratio) });
  return { groups: [...a.groups, ...b.groups], splits: [{ split: node, rect }, ...a.splits, ...b.splits] };
}

/** This close to an edge, as a share of the size, a tab that is let go splits the group. */
const EDGE = 0.25;

/** The side of a box the point is nearest to, or null in the middle. */
export function sideAt(
  x: number, y: number, box: { left: number; top: number; width: number; height: number },
): Side | null {
  const across = (x - box.left) / box.width;
  const down = (y - box.top) / box.height;
  const distances: Array<[Side, number]> = [
    ["left", across], ["right", 1 - across], ["top", down], ["bottom", 1 - down],
  ];
  const [side, distance] = distances.reduce((best, item) => (item[1] < best[1] ? item : best));
  return distance < EDGE ? side : null;
}

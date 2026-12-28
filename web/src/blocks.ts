import type { BlocksView, BlockView } from "./types";

/** One stud of a brick, in tokens. */
export const STUD_TOKENS = 200;
export const PRESETS = ["minimal", "coding", "all"] as const;

export function studs(tokens: number): number {
  return Math.max(1, Math.round(tokens / STUD_TOKENS));
}

/** What every request holds before anything is said, with these blocks on. */
export function fixedTokens(view: BlocksView, on: readonly string[] = view.on): number {
  const chosen = new Set(on);
  const blocks = view.blocks.filter(({ id }) => chosen.has(id)).reduce((sum, { tokens }) => sum + tokens, 0);
  const lookup = view.lookup.blocks.some((id) => chosen.has(id)) ? view.lookup.tokens : 0;
  return view.basic.tokens + (view.project_tokens ?? 0) + lookup + blocks;
}

/** What cannot be on now makes no difference to which preset this is. */
export function presetOf(view: BlocksView, on: readonly string[]): string {
  if (sameSet(on, view.on)) return view.preset;
  const usable = new Set(view.blocks.filter((block) => !waits(view, block)).map(({ id }) => id));
  return PRESETS.find((name) => sameSet(on, view.presets[name].filter((id) => usable.has(id)))) ?? "";
}

/** Not set up yet, or off until someone asks for it. */
function waits(view: BlocksView, block: BlockView): boolean {
  return Boolean(block.needs) || (block.switch === "knowledge.enabled" && !view.on.includes(block.id));
}

export function presetBlocks(view: BlocksView, name: string): string[] {
  return (view.presets[name] ?? []).filter((id) => view.blocks.some((block) => block.id === id && !waits(view, block)));
}

export function sameSet(left: readonly string[], right: readonly string[]): boolean {
  return left.length === right.length && left.every((id) => right.includes(id));
}

/** The name of the user's own set that this is. */
export function savedName(view: BlocksView, on: readonly string[]): string {
  return view.saved?.find(({ blocks }) => sameSet(blocks, on))?.name ?? "";
}

export function shortTokens(tokens: number): string {
  return tokens < 1000 ? String(tokens) : `${(tokens / 1000).toFixed(1)}k`;
}

import type { BlocksView, BlockTool, BlockView } from "./types";

export const PRESETS = ["bare", "minimal", "coding", "all"] as const;

/** The kinds of blocks, in the order of the bar. */
export const GROUPS = ["basic", "knowledge", "teamwork", "online", "code"] as const;
/** The tools for looking up rarely used ones. They come along with the first block that has any. */
export const LOOKUP = "lookup";

export type Share = { id: string; group: string; tokens: number };

/** What the total is made of, kind by kind and the largest first. */
export function shares(view: BlocksView, on: readonly string[] = view.on): Share[] {
  const all: Share[] = [
    { id: "basic", group: "basic", tokens: view.basic.tokens },
    { id: "project", group: "basic", tokens: view.project_tokens ?? 0 },
    { id: "instructions", group: "basic", tokens: view.work_tokens ?? 0 },
    { id: LOOKUP, group: "basic", tokens: lookupTokens(view, on) },
    { id: "offer", group: "basic", tokens: offerTokens(view, on) },
    ...view.blocks.filter(({ id }) => on.includes(id)),
  ];
  return GROUPS.flatMap((group) => all.filter((share) => share.group === group && share.tokens > 0)
    .sort((left, right) => right.tokens - left.tokens));
}

function lookupTokens(view: BlocksView, on: readonly string[]): number {
  return view.lookup.blocks.some((id) => on.includes(id)) ? view.lookup.tokens : 0;
}

function offerTokens(view: BlocksView, on: readonly string[]): number {
  return view.offer?.blocks.some((id) => !on.includes(id)) ? view.offer.tokens : 0;
}

/** What every request holds before anything is said, with these blocks on. */
export function fixedTokens(view: BlocksView, on: readonly string[] = view.on): number {
  return shares(view, on).reduce((sum, { tokens }) => sum + tokens, 0);
}

/** Background commands are nothing without commands, so one comes and goes with the other. */
export function together(before: readonly string[], on: readonly string[]): string[] {
  if (!on.includes("background") || on.includes("shell")) return [...on];
  return before.includes("shell") ? on.filter((id) => id !== "background") : [...on, "shell"];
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

/** The view with these tools on or off, until the server has answered with what that really costs. */
export function withTools(view: BlocksView, names: readonly string[], on: boolean): BlocksView {
  const turn = <T extends { tokens: number; tools: BlockTool[] }>(row: T): T => {
    let { tokens } = row;
    const tools = row.tools.map((tool) => {
      if (!names.includes(tool.name) || Boolean(tool.off) !== on) return tool;
      tokens += on ? tool.tokens : -tool.tokens;
      return { ...tool, off: on ? undefined : tool.name };
    });
    return { ...row, tokens, tools };
  };
  return { ...view, basic: turn(view.basic), blocks: view.blocks.map(turn) };
}

/** The tools of this block are not there, whatever their own switches say. */
export function isIdle(view: BlocksView, id: string): boolean {
  const block = view.blocks.find((item) => item.id === id);
  return Boolean(block) && block?.needs !== "tools" && !view.on.includes(id);
}

export function toolsOff(tools: readonly BlockTool[]): number {
  return tools.filter(({ off }) => off).length;
}

export function shortTokens(tokens: number): string {
  return tokens < 1000 ? String(tokens) : `${(tokens / 1000).toFixed(1)}k`;
}

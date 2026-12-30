import type { BlocksView, BlockTool } from "./types";

/** The kinds of blocks, in the order of the bar. */
export const GROUPS = ["basic", "knowledge", "teamwork", "online", "code"] as const;
/** The tools for looking up rarely used ones. They come along with the first block that has any. */
export const LOOKUP = "lookup";

export type Share = { id: string; group: string; tokens: number };

/** What the total is made of, kind by kind and the largest first. */
export function shares(view: BlocksView, on: readonly string[] = view.on): Share[] {
  const all: Share[] = [
    { id: "basic", group: "basic", tokens: view.basic.tokens },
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

export function toolsOff(tools: readonly BlockTool[]): number {
  return tools.filter(({ off }) => off).length;
}

export function shortTokens(tokens: number): string {
  return tokens < 1000 ? String(tokens) : `${(tokens / 1000).toFixed(1)}k`;
}

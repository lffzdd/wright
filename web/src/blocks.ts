import type { BlocksView, BlockTool, BlockView } from "./types";

/** The kinds of blocks, in the order of the bar. */
export const GROUPS = ["basic", "knowledge", "teamwork", "online", "code"] as const;
/** The tools for looking up rarely used ones. They come along with the first block that has any. */
export const LOOKUP = "lookup";

export type Share = { id: string; group: string; tokens: number };

/** The blocks as they are with these on. Reading lists the tools that search, which count only without commands. */
export function withSearch(view: BlocksView, on: readonly string[] = view.on): BlockView[] {
  const { search, blocks } = view;
  if (!search?.length) return blocks;
  const covered = on.includes("shell");
  const found = covered ? search.map((tool) => ({ ...tool, covered })) : search;
  const more = covered ? 0 : search.reduce((sum, { tokens, off }) => off ? sum : sum + tokens, 0);
  return blocks.map((block) => block.id === "read"
    ? { ...block, tokens: block.tokens + more, tools: [...block.tools, ...found] } : block);
}

/** What the total is made of, kind by kind and the largest first. */
export function shares(view: BlocksView, on: readonly string[] = view.on): Share[] {
  const all: Share[] = [
    { id: "basic", group: "basic", tokens: view.basic.tokens },
    { id: LOOKUP, group: "basic", tokens: looksUp(view, on) ? view.lookup.tokens : 0 },
    { id: "offer", group: "basic", tokens: offerTokens(view, on) },
    ...withSearch(view, on).filter(({ id }) => on.includes(id)).map(({ id, group, tokens }) => (
      { id, group, tokens: tokens + (looksUp(view, on) ? 0 : view.lookup.in_full?.[id] ?? 0) })),
  ];
  return GROUPS.flatMap((group) => all.filter((share) => share.group === group && share.tokens > 0)
    .sort((left, right) => right.tokens - left.tokens));
}

function looksUp(view: BlocksView, on: readonly string[]): boolean {
  return view.lookup.blocks.some((id) => on.includes(id));
}

function offerTokens(view: BlocksView, on: readonly string[]): number {
  return view.offer?.blocks.some((id) => !on.includes(id)) ? view.offer.tokens : 0;
}

/** What every request holds before anything is said, with these blocks on. */
export function fixedTokens(view: BlocksView, on: readonly string[] = view.on): number {
  return shares(view, on).reduce((sum, { tokens }) => sum + tokens, 0);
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
  const search = view.search && turn({ tokens: 0, tools: view.search }).tools;
  return { ...view, search, basic: turn(view.basic), blocks: view.blocks.map(turn) };
}

export function toolsOff(tools: readonly BlockTool[]): number {
  return tools.filter(({ off }) => off).length;
}

export function shortTokens(tokens: number): string {
  return tokens < 1000 ? String(tokens) : `${(tokens / 1000).toFixed(1)}k`;
}

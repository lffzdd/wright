import { createContext, useContext } from "react";
import { useT } from "../../i18n";
import type { BlocksView, BlockView, Work } from "../../types";

const PREFIX = "work:";
export const isWork = (id: string) => id.startsWith(PREFIX);
export const brickOf = (workId: string) => PREFIX + workId;
export const workOfBrick = (id: string) => id.slice(PREFIX.length);

/** What a work is kept to, and the way to change it. */
export type Pick = { chosen: string[]; choose: (ids: string[]) => void };

type WorkBricks = {
  works: Work[];
  open?: (id: string) => void;
  /** Why a model chose a block. */
  reasons?: Record<string, string>;
  /** What the work on the bench has of the documents, the MCP servers and the skills. */
  choices?: { projectId: string | null; knowledge: Pick; servers: Pick; skills: Pick };
};

/** The blocks of which a work can have a part. */
const CHOICE_OF: Record<string, "knowledge" | "servers" | "skills"> = { knowledge: "knowledge", mcp: "servers", skills: "skills" };

/** The other works, which stand among the blocks on the workbench. Elsewhere there are none. */
export const WorkBricksContext = createContext<WorkBricks | null>(null);

/** The work that a brick is; undefined for an ordinary block. */
export function useBrickWork(id: string): { work: Work; open: () => void } | undefined {
  const bricks = useContext(WorkBricksContext);
  const work = id.startsWith(PREFIX) ? bricks?.works.find((item) => PREFIX + item.id === id) : undefined;
  return work && bricks ? { work, open: () => bricks.open?.(work.id) } : undefined;
}

/** What a block or a work is called and said to do. */
export function useBrickWords(): (id: string) => { name: string; hint: string; about: string } {
  const tr = useT();
  const bricks = useContext(WorkBricksContext);
  return (id) => {
    const work = id.startsWith(PREFIX) ? bricks?.works.find((item) => PREFIX + item.id === id) : undefined;
    if (work) return { name: work.name, hint: work.description, about: tr("web.work.fitted_about") };
    const chosen = id in CHOICE_OF ? bricks?.choices?.[CHOICE_OF[id]].chosen : undefined;
    const usual = bricks?.reasons?.[id] || tr(`web.block.${id}.hint`);
    const hint = chosen?.length ? tr(`web.work.count.${id}`, { count: chosen.length }) : usual;
    return { name: tr(`web.block.${id}`), hint, about: tr(`web.block.${id}.about`) };
  };
}

/** The instructions cost what the text of the work does. */
export const weighed = (view: BlocksView, { instruction_tokens: tokens }: Work): BlocksView => ({
  ...view, blocks: view.blocks.map((block) => block.id === "instructions" ? { ...block, tokens, prompt_tokens: tokens } : block),
});

/** A block without the servers or skills that the work does not have. */
function partOf(block: BlockView, work: Work): BlockView {
  const chosen = block.id in CHOICE_OF ? work[CHOICE_OF[block.id]] : [];
  if (!block.parts || !chosen.length) return block;
  const without = Object.entries(block.parts).filter(([id]) => !chosen.includes(id));
  const saved = without.reduce((sum, [, tokens]) => sum + tokens, 0);
  const tools = block.id === "mcp"
    ? block.tools.filter(({ name }) => !without.some(([server]) => name.startsWith(`mcp__${server}__`))) : block.tools;
  // The list of skills is a part of the prompt; what servers cost is in their tools.
  const prompt = block.id === "skills" ? block.prompt_tokens - saved : block.prompt_tokens;
  return { ...block, tokens: Math.max(0, block.tokens - saved), prompt_tokens: Math.max(0, prompt), tools };
}

/** The board of a work: its blocks, and the other works as bricks among them. */
export function boardOf(view: BlocksView, work: Work, others: Work[]): BlocksView {
  const bricks: BlockView[] = others.map(({ id, mention_tokens: tokens }) => (
    { id: PREFIX + id, group: "teamwork", tokens, prompt_tokens: tokens, tools: [], switch: "", needs: "" }));
  const fitted = work.works.map((id) => PREFIX + id).filter((id) => bricks.some((brick) => brick.id === id));
  return {
    ...view, blocks: [...weighed(view, work).blocks.map((block) => partOf(block, work)), ...bricks], on: [...(work.blocks ?? view.on), ...fitted], preset: "",
    locked: undefined,
  };
}

/** What to save for a board. Works are started as subagents, so they come and go with that block. */
export function fromBoard(before: string[], given: string[]): { blocks: string[]; works: string[] } {
  const works = given.filter((id) => id.startsWith(PREFIX)).map((id) => id.slice(PREFIX.length));
  const blocks = given.filter((id) => !id.startsWith(PREFIX));
  if (!works.length || blocks.includes("agents")) return { blocks, works };
  return before.includes("agents") ? { blocks, works: [] } : { blocks: [...blocks, "agents"], works };
}

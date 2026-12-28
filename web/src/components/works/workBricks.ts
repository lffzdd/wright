import { createContext, useContext } from "react";
import { together } from "../../blocks";
import { useT } from "../../i18n";
import type { BlocksView, BlockView, Work } from "../../types";

const PREFIX = "work:";
export const isWork = (id: string) => id.startsWith(PREFIX);

type WorkBricks = {
  works: Work[];
  open: (id: string) => void;
  /** What the knowledge block of the work on the bench looks in. */
  sources?: { chosen: string[]; choose: (ids: string[]) => void; projectId: string | null };
};

/** The other works, which stand among the blocks on the workbench. Elsewhere there are none. */
export const WorkBricksContext = createContext<WorkBricks | null>(null);

/** The work that a brick is; undefined for an ordinary block. */
export function useBrickWork(id: string): { work: Work; open: () => void } | undefined {
  const bricks = useContext(WorkBricksContext);
  const work = id.startsWith(PREFIX) ? bricks?.works.find((item) => PREFIX + item.id === id) : undefined;
  return work && bricks ? { work, open: () => bricks.open(work.id) } : undefined;
}

/** What a block or a work is called and said to do. */
export function useBrickWords(): (id: string) => { name: string; hint: string; about: string } {
  const tr = useT();
  const bricks = useContext(WorkBricksContext);
  return (id) => {
    const work = id.startsWith(PREFIX) ? bricks?.works.find((item) => PREFIX + item.id === id) : undefined;
    if (work) return { name: work.name, hint: work.description, about: tr("web.work.fitted_about") };
    const count = id === "knowledge" ? bricks?.sources?.chosen.length : 0;
    const hint = count ? tr("web.work.sources_count", { count }) : tr(`web.block.${id}.hint`);
    return { name: tr(`web.block.${id}`), hint, about: tr(`web.block.${id}.about`) };
  };
}

/** The board of a work: its blocks, and the other works as bricks among them. */
export function boardOf(view: BlocksView, work: Work, others: Work[]): BlocksView {
  const bricks: BlockView[] = others.map(({ id, mention_tokens: tokens }) => (
    { id: PREFIX + id, group: "teamwork", tokens, prompt_tokens: tokens, tools: [], switch: "", needs: "" }));
  const fitted = work.works.map((id) => PREFIX + id).filter((id) => bricks.some((brick) => brick.id === id));
  return {
    ...view, blocks: [...view.blocks, ...bricks], on: [...(work.blocks ?? view.on), ...fitted], preset: "",
    locked: undefined, work_tokens: work.instruction_tokens,
  };
}

/** What to save for a board. Works are started as subagents, so they come and go with that block. */
export function fromBoard(before: string[], given: string[]): { blocks: string[]; works: string[] } {
  const works = given.filter((id) => id.startsWith(PREFIX)).map((id) => id.slice(PREFIX.length));
  const blocks = together(before, given).filter((id) => !id.startsWith(PREFIX));
  if (!works.length || blocks.includes("agents")) return { blocks, works };
  return before.includes("agents") ? { blocks, works: [] } : { blocks: [...blocks, "agents"], works };
}

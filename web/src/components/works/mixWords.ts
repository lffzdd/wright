import type { Mix } from "../../app/useMixes";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { brickOf, isWork } from "./workBricks";

/** So many changes are named; more are only counted. */
const NAMED = 2;

/** What blocks put together for one conversation are called: by what is different from their preset. */
export function useMixWords(works: Work[]): (mix: Mix) => { short: string; all: string } {
  const tr = useT();
  return ({ work, blocks, added, removed }) => {
    const word = (id: string) => isWork(id)
      ? works.find((item) => brickOf(item.id) === id)?.name ?? "" : tr(`web.block.${id}`);
    const name = works.find(({ id }) => id === work)?.name ?? "";
    const changes = [
      ...added.map((id) => `+${word(id)}`), ...removed.map((id) => `−${word(id)}`),
    ];
    const all = `${name} ${changes.join(" ")}`;
    if (!blocks.length) return { short: `${name} · ${tr("web.board.bare")}`, all };
    return { short: changes.length > NAMED ? `${name} · ${tr("web.board.changed", { count: changes.length })}` : all, all };
  };
}

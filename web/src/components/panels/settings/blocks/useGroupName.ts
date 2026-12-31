import { useT } from "../../../../i18n";
import type { BlockPlace } from "../../../../types";
import { useBrickWords } from "../../../works/workBricks";

/** The names that a group comes with begin like this, and are shown in the language of the page. */
const OURS = "@";

/** What a group is called: by the user, by us, or else by the first block in it. */
export function useGroupName(): (place: BlockPlace) => string {
  const tr = useT();
  const words = useBrickWords();
  return ({ name, blocks }) => {
    if (name.startsWith(OURS)) return tr(`web.blocks.pack.${name.slice(OURS.length)}`);
    return name || tr("web.blocks.pack.unnamed", { name: words(blocks[0]).name });
  };
}

/** A name as it is stored. */
export const givenName = (text: string) => text.trim().replace(/^@+/, "");

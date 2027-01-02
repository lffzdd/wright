import { Cube } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import type { BlockMark } from "../../types";
import { BlockChip } from "../cards/BlockChip";

/** Marks where the person changed the blocks or the preset themselves, between two messages. */
export function BlocksDivider({ change: { added = [], removed = [], work_name: work } }: { change: BlockMark }) {
  const tr = useT();
  if (work !== undefined) {
    // A preset stands for its blocks; which ones differ is told on pointing at it.
    const list = (sign: string, ids: string[]) => ids.map((id) => `${sign}${tr(`web.block.${id}`)}`);
    return <p className="blocks-divider" data-tip={[...list("+", added), ...list("−", removed)].join("  ") || undefined}>
      <Cube size={13} aria-hidden="true" />{tr("web.offer.other_preset", { name: work || tr("web.work.default") })}</p>;
  }
  return <p className="blocks-divider">
    <Changed words={tr("web.offer.you_added")} ids={added} />
    <Changed words={tr("web.offer.you_removed")} ids={removed} gone />
  </p>;
}

function Changed({ words, ids, gone }: { words: string; ids: string[]; gone?: boolean }) {
  if (!ids.length) return null;
  return <span className="blocks-changed">{words} {ids.map((id) => <BlockChip key={id} id={id} gone={gone} />)}</span>;
}

import { Cube } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import type { BlockMark } from "../../types";

/** Marks where the person changed the blocks or the preset themselves, between two messages. */
export function BlocksDivider({ change }: { change: BlockMark }) {
  const tr = useT();
  const names = (ids: string[] = []) => ids.map((id) => tr(`web.block.${id}`)).join(tr("web.tools.between"));
  const added = names(change.added);
  const removed = names(change.removed);
  let blocks = "";
  if (added && removed) blocks = tr("web.offer.changed_names", { added, removed });
  else if (added) blocks = tr("web.offer.added_names", { names: added });
  else if (removed) blocks = tr("web.offer.removed_names", { names: removed });
  const work = change.work_name === undefined ? ""
    : tr("web.offer.other_preset", { name: change.work_name || tr("web.work.default") });
  // A preset stands for its blocks; which ones differ is told on pointing at it.
  return <p className="blocks-divider" title={work && blocks ? blocks : undefined}>
    <span className="compaction-rule" aria-hidden="true" />
    <span className="blocks-divider-label"><Cube size={12} aria-hidden="true" />{work || blocks}</span>
    <span className="compaction-rule" aria-hidden="true" />
  </p>;
}

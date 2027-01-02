import { Cube } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import type { BlockMark } from "../../types";

/** Marks where the conversation went on with other blocks or another preset. */
export function BlocksDivider({ change }: { change: BlockMark }) {
  const tr = useT();
  const names = (ids: string[]) => ids.map((id) => tr(`web.block.${id}`)).join(tr("web.tools.between"));
  const parts = [
    change.added?.length ? tr("web.offer.added_names", { names: names(change.added) }) : "",
    change.removed?.length ? tr("web.offer.removed_names", { names: names(change.removed) }) : "",
  ].filter(Boolean).join(" · ");
  const work = change.work_name === undefined ? ""
    : tr("web.offer.other_preset", { name: change.work_name || tr("web.work.default") });
  // A preset stands for its blocks; which ones differ is told on pointing at it.
  return <p className="wake-divider" title={work && parts ? parts : undefined}>
    <Cube size={12} aria-hidden="true" /><span>{work || parts}</span>
  </p>;
}

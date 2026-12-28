import { useT } from "../../../../i18n";
import type { SectionContext } from "../entries";

/** On a feature's own page: it is switched on, but its block is not on the board. */
export function MissingBlock({ id, blocks }: { id: string; blocks: SectionContext["blocks"] }) {
  const tr = useT();
  const { view } = blocks;
  return <span className="blocks-missing"><span>{tr("web.blocks.missing")}</span>
    <button type="button" className="button sbtn" disabled={Boolean(view?.locked)}
      onClick={() => { void blocks.choose([...(view?.on ?? []), id]); }}>{tr("web.blocks.put_on")}</button></span>;
}

export function blockMissing(blocks: SectionContext["blocks"], id: string): boolean {
  return Boolean(blocks.view && !blocks.view.on.includes(id));
}

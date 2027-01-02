import { useContext } from "react";
import groups from "../../block-groups.json";
import { useT } from "../../i18n";
import { BlockIcon } from "../panels/settings/blocks/BlockIcon";
import { OfferContext } from "../timeline/offer";

/** The kind of a block, which gives it its colour. Known here because a record is shown without asking the server. */
export const groupOf = (id: string): string | undefined => (groups as Record<string, string>)[id];

/** A block by its icon, name and colour, in the words of a conversation. It opens what the block is. */
export function BlockChip({ id, gone = false }: {
  id: string;
  /** Taken off or not put on, so it has no colour. */
  gone?: boolean;
}) {
  const tr = useT();
  const { show } = useContext(OfferContext);
  const look = {
    className: "block-chip", "data-group": gone ? undefined : groupOf(id), "data-tip": tr(`web.block.${id}.hint`),
  };
  const content = <><BlockIcon id={id} size={13} /><span>{tr(`web.block.${id}`)}</span></>;
  if (!show) return <span {...look}>{content}</span>;
  return <button type="button" {...look} aria-haspopup="dialog" onClick={() => show(id)}>{content}</button>;
}

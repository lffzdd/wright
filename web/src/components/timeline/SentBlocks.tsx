import { Check } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import { BlockIcon } from "../panels/settings/blocks/BlockIcon";

/** The person's answer to a suggestion: taking it is their turn to speak, though they typed nothing. */
export function SentBlocks({ ids, tocId, enter }: { ids: string[]; tocId?: string; enter?: boolean }) {
  const tr = useT();
  return <div className={`msg-row user-msg${enter ? " enter" : ""}`} data-toc-id={tocId}>
    <div className="msg-card sent-blocks">
      <span className="sent-blocks-did"><Check size={13} weight="bold" aria-hidden="true" />{tr("web.offer.taken")}</span>
      {ids.map((id) => <span key={id} className="sent-blocks-name" title={tr(`web.block.${id}.hint`)}>
        <BlockIcon id={id} size={14} />{tr(`web.block.${id}`)}</span>)}
    </div>
  </div>;
}

import { Check, X } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import { BlockChip } from "../cards/BlockChip";

/** The person's answer to a suggestion: taking or refusing it is their turn to speak, though they typed nothing. */
export function SentBlocks({ ids, refused = false, words, tocId, enter }: {
  ids: string[]; refused?: boolean;
  /** What they said instead. */
  words?: string;
  tocId?: string; enter?: boolean;
}) {
  const tr = useT();
  return <div className={`msg-row user-msg${enter ? " enter" : ""}`} data-toc-id={tocId}>
    <div className="msg-card sent-blocks">
      {refused ? <span className="sent-blocks-did"><X size={13} weight="bold" aria-hidden="true" />{tr("web.offer.declined")}</span>
        : <span className="sent-blocks-did taken">
          <Check size={13} weight="bold" aria-hidden="true" />{tr("web.offer.added")}</span>}
      {ids.map((id) => <BlockChip key={id} id={id} gone={refused} />)}
      {words && <span className="sent-blocks-words">{words}</span>}
    </div>
  </div>;
}

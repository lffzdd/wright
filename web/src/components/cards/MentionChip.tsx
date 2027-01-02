import { ChatCircle, File } from "@phosphor-icons/react";
import { useContext, useState } from "react";
import { WorksContext } from "../../app/useWorks";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { useOpenFile } from "../code/openFile";
import type { Mention } from "../session/mentions";
import { OfferContext } from "../timeline/offer";
import { Drawer, HelpTip } from "../ui/Drawer";
import { WorkGlyph, WorkIcon } from "../works/WorkIcon";
import { BlockChip, groupOf } from "./BlockChip";

/** Nothing opens from inside the details. */
const STILL = { running: false };

/** How what a message names looks: its icon, name and colour. */
function useLook({ kind, name }: Mention) {
  const works = useContext(WorksContext)?.mentions?.works;
  const work = kind === "preset" ? works?.find((item) => item.name === name) : undefined;
  const short = kind === "file" ? name.split("/").filter(Boolean).at(-1) ?? name : name;
  const look = {
    className: "block-chip mention-chip", "data-kind": kind, "data-color": work?.color,
    "data-tip": kind === "file" && short !== name ? name : undefined,
  };
  const content = <>{kind === "preset" && <WorkGlyph work={work} size={13} />}
    {kind === "conversation" && <ChatCircle size={13} weight="bold" aria-hidden="true" />}
    {kind === "file" && <File size={13} weight="bold" aria-hidden="true" />}<span>{short}</span></>;
  return { work, look, content };
}

/** It without anything to open: in the box where the message is written. */
export function MentionMark({ mention }: { mention: Mention }) {
  const { look, content } = useLook(mention);
  return <span {...look}>{content}</span>;
}

/** What a sent message names. A file opens; the others say what the agent was told. */
export function MentionChip({ mention }: { mention: Mention }) {
  const [open, setOpen] = useState(false);
  const openFile = useOpenFile();
  const { work, look, content } = useLook(mention);
  const { kind, name } = mention;
  if (kind === "file") {
    return openFile ? <button type="button" {...look} onClick={() => openFile(name)}>{content}</button>
      : <span {...look}>{content}</span>;
  }
  return <>
    <button type="button" {...look} aria-haspopup="dialog" onClick={() => setOpen(true)}>{content}</button>
    {open && <MentionDrawer mention={mention} work={work} onClose={() => setOpen(false)} />}
  </>;
}

/** What was named, and the words that the agent got about it with the message. */
function MentionDrawer({ mention: { kind, name, id, told }, work, onClose }: {
  mention: Mention; work?: Work; onClose: () => void;
}) {
  const tr = useT();
  const inside = useContext(WorksContext);
  const session = id ? inside?.mentions?.sessions.find((item) => item.session_id.startsWith(id)) : undefined;
  const go = (act: () => void) => () => { onClose(); act(); };
  const { edit, openSession } = inside ?? {};
  const foot = <>
    {work && edit && <button type="button" className="button" onClick={go(() => edit(work.id))}>{tr("web.mention.edit_preset")}</button>}
    {session && openSession && <button type="button" className="button"
      onClick={go(() => void openSession(session.session_id))}>{tr("web.mention.open_conversation")}</button>}
  </>;
  const head = <div className="listing-head">
    {kind === "preset" ? <WorkIcon work={work} size="medium" />
      : <span className="work-icon medium" data-color="violet" aria-hidden="true"><ChatCircle size={18} /></span>}
    <div className="listing-who"><h2>{name}</h2></div>
  </div>;
  return <Drawer title={name} head={head} onClose={onClose} className="block-drawer"
    footer={(work && edit) || (session && openSession) ? foot : undefined}>
    {work?.description && <p>{work.description}</p>}
    {work?.blocks && <div className="mention-blocks"><OfferContext value={STILL}>
      {work.blocks.filter(groupOf).map((block) => <BlockChip key={block} id={block} />)}</OfferContext></div>}
    {told && <section className="mention-told">
      <h3>{tr("web.mention.told")}<HelpTip text={tr("web.mention.told_help")} /></h3>
      <p>{told.slice(1, -1)}</p>
    </section>}
  </Drawer>;
}

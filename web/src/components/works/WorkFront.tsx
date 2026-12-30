import { SlidersHorizontal } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { BlockIcon } from "../panels/settings/blocks/BlockIcon";
import { WorkIcon } from "./WorkIcon";

/** So many blocks are named; the rest are counted. */
const NAMED = 5;

/** What an empty conversation shows of the work that will answer: who it is, what it is made of, how to begin. */
export function WorkFront({ work, onEdit }: { work: Work; onEdit?: () => void }) {
  const tr = useT();
  return <>
    <WorkIcon work={work} size="large" />
    <h1 className="welcome-title">{work.name}</h1>
    {work.description && <p className="hint">{work.description}</p>}
    <button type="button" className="work-made-of" onClick={onEdit} disabled={!onEdit}
      aria-label={tr("web.work.edit_named", { name: work.name })}>
      <WorkBlocks work={work} most={NAMED} />
      {onEdit && <span className="work-chip act"><SlidersHorizontal size={13} />{tr("web.work.edit")}</span>}
    </button>
  </>;
}

/** Its blocks by name: all of them, or the first `most` and how many more. */
export function WorkBlocks({ work, most = Infinity }: { work: Work; most?: number }) {
  const tr = useT();
  if (work.blocks === null) {
    return <span className="work-chip"><BlockIcon id="pill" size={13} />{tr("web.work.follows")}</span>;
  }
  return <>
    {work.blocks.slice(0, most).map((id) => <span key={id} className="work-chip">
      <BlockIcon id={id} size={13} />{tr(`web.block.${id}`)}</span>)}
    {work.blocks.length > most && <span className="work-chip">+{work.blocks.length - most}</span>}
  </>;
}

/** Ways to begin, by name. */
export function WorkStarters({ work, onPick }: { work: Work; onPick: (prompt: string) => void }) {
  if (!work.starters.length) return null;
  return <div className="work-begin">{work.starters.map(({ title, prompt }, index) => (
    <button type="button" key={`${title}-${index}`} className="button" title={prompt} onClick={() => onPick(prompt)}>
      {title}</button>
  ))}</div>;
}

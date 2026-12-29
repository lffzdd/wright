import { BookOpen, Bug, Compass, Lightning, SlidersHorizontal } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { BlockIcon } from "../panels/settings/blocks/BlockIcon";
import { WorkIcon } from "./WorkIcon";

const STARTER_ICONS = [Compass, Bug, BookOpen, Lightning];
/** So many blocks are named; the rest are counted. */
const NAMED = 5;

/** What an empty conversation shows of the work that will answer: who it is, what it is made of, how to begin. */
export function WorkFront({ work, projectName, onEdit }: { work: Work; projectName: string; onEdit?: () => void }) {
  const tr = useT();
  return <>
    <WorkIcon work={work} size="large" />
    <h1 className="welcome-title">{work.name}</h1>
    <p className="hint">{work.description || tr("web.welcome_help", { name: projectName })}</p>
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

/** Ways to begin; only their names for a work that has something to go on with. */
export function WorkStarters({ work, compact, onPick }: {
  work: Work; compact?: boolean; onPick: (prompt: string) => void;
}) {
  if (!work.starters.length) return null;
  if (compact) {
    return <div className="work-begin">{work.starters.map(({ title, prompt }, index) => (
      <button type="button" key={`${title}-${index}`} className="button" title={prompt} onClick={() => onPick(prompt)}>
        {title}</button>
    ))}</div>;
  }
  return <div className="welcome-starters sugs">
    {work.starters.map(({ title, prompt }, index) => {
      const StarterIcon = STARTER_ICONS[index % STARTER_ICONS.length];
      return <button type="button" key={`${title}-${index}`} className="welcome-starter sug" onClick={() => onPick(prompt)}>
        <b><StarterIcon className="ic" size={15} aria-hidden="true" />{title}</b><span>{prompt}</span>
      </button>;
    })}
  </div>;
}

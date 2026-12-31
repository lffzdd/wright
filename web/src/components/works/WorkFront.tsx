import { useT } from "../../i18n";
import type { Work } from "../../types";
import { BlockIcon } from "../panels/settings/blocks/BlockIcon";
import { WorkIcon } from "./WorkIcon";

/** What an empty conversation shows of the work that will answer. What it is made of is on the board below. */
export function WorkFront({ work }: { work: Work }) {
  return <>
    <WorkIcon work={work} size="large" />
    <h1 className="welcome-title">{work.name}</h1>
    {work.description && <p className="hint">{work.description}</p>}
  </>;
}

/** Its blocks by name. */
export function WorkBlocks({ work }: { work: Work }) {
  const tr = useT();
  if (work.blocks === null) {
    return <span className="work-chip"><BlockIcon id="pill" size={13} />{tr("web.work.follows")}</span>;
  }
  return <>
    {work.blocks.map((id) => <span key={id} className="work-chip">
      <BlockIcon id={id} size={13} />{tr(`web.block.${id}`)}</span>)}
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

import { useT } from "../../i18n";
import type { SharedWork, Work } from "../../types";
import { WorkBlocks } from "./WorkFront";
import { WorkIcon } from "./WorkIcon";

/** A work from a file, before it is added: what it can use, and all it is told to do. */
export function SharedWorkView({ shared: { work, includes, missing } }: { shared: SharedWork }) {
  const tr = useT();
  return <div className="shared-work">
    <WorkSummary work={work} />
    {includes.length > 0 && <h3>{tr("web.work.import_includes")}</h3>}
    {includes.map((item) => <WorkSummary key={item.id} work={item} />)}
    {missing.length > 0 && <p className="hint">{tr("web.work.import_missing", { names: missing.join(", ") })}</p>}
    <p className="hint">{tr("web.work.import_note")}</p>
  </div>;
}

function WorkSummary({ work }: { work: Work }) {
  const tr = useT();
  return <section>
    <header><WorkIcon work={work} size="medium" /><div><b>{work.name}</b><span>{work.description}</span></div></header>
    <div className="shared-blocks"><WorkBlocks work={work} /></div>
    {work.instructions ? <pre tabIndex={0} aria-label={tr("web.block.instructions")}>{work.instructions}</pre>
      : <p className="hint">{tr("web.work.import_silent")}</p>}
  </section>;
}

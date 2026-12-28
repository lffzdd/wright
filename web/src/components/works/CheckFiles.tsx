import { useState } from "react";
import { useT } from "../../i18n";
import type { CheckAnswer } from "../../types";
import { DiffViewer } from "../code/DiffViewer";
import { Drawer } from "../ui/Drawer";

type Change = NonNullable<CheckAnswer["changes"]>[number];

/** What an answer did to the files. The copy is gone, so what changed is shown from here. */
export function CheckFiles({ changes }: { changes: Change[] }) {
  const tr = useT();
  const [open, setOpen] = useState("");
  if (!changes.length) return null;
  return <>
    <ul className="check-files" aria-label={tr("web.check.files")}>{changes.map((change) => <li key={change.path}>
      <button type="button" className="text-button" onClick={() => setOpen(change.path)}><ChangedFile change={change} /></button>
    </li>)}</ul>
    {open && <Drawer title={tr("web.check.files")} className="check-drawer" onClose={() => setOpen("")}>
      <div className="changes-panel check-diffs">{changes.map((change) => <section key={change.path}
        aria-label={change.path} ref={change.path === open ? scrollHere : undefined}>
        <h3><ChangedFile change={change} /></h3>
        {change.patch ? <DiffViewer embedded patch={change.patch} filename={change.path} />
          : <p className="hint">{tr("web.check.no_patch")}</p>}
      </section>)}</div>
    </Drawer>}
  </>;
}

const scrollHere = (section: HTMLElement | null) => section?.scrollIntoView?.({ block: "start" });

function ChangedFile({ change }: { change: Change }) {
  return <><code>{change.path}</code>
    {change.additions > 0 && <span className="add-n">+{change.additions}</span>}
    {change.deletions > 0 && <span className="del-n">−{change.deletions}</span>}</>;
}

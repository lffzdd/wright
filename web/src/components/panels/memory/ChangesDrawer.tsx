import { useState } from "react";
import { useT } from "../../../i18n";
import { Drawer } from "../../ui/Drawer";
import { ChangeItem } from "./ChangeItem";
import { dayHeading } from "./labels";
import type { Change, MemorySnapshot, OpenMemory, RunAction } from "./types";

const PAGE = 30;
const KIND_OF = { fact: "facts", episode: "episodes", commitment: "commitments" } as const;

/** The memory a change is about, when it is still there. */
function targetOf(data: MemorySnapshot, change: Change): OpenMemory | null {
  if (change.target_type === "other") return null;
  const kind = KIND_OF[change.target_type];
  const there = data[kind].some((item: { id: string }) => item.id === change.target_id);
  return there ? { kind, id: change.target_id } : null;
}

/** Everything that changed in memory lately, newest first. */
export function ChangesDrawer({ projectId, data, run, onClose, onOpen }: {
  projectId: string; data: MemorySnapshot; run: RunAction; onClose: () => void; onOpen: (target: OpenMemory) => void;
}) {
  const tr = useT();
  const [shown, setShown] = useState(PAGE);
  const groups = new Map<string, Change[]>();
  for (const change of data.changes.slice(0, shown)) {
    const day = dayHeading(tr, change.at);
    groups.set(day, [...groups.get(day) ?? [], change]);
  }
  return <Drawer title={tr("web.memory.changes")} onClose={onClose}>
    {!data.changes.length && <p className="hint">{tr("web.memory.empty.changes")}</p>}
    {[...groups].map(([day, items]) => <section key={day} className="mem-group">
      <header className="mem-group-head"><h3>{day}</h3></header>
      <ol className="mem-changes">{items.map((change) => {
        const target = targetOf(data, change);
        return <ChangeItem key={change.id} projectId={projectId} change={change} run={run}>
          {target && <button type="button" className="text-button" onClick={() => onOpen(target)}>{tr("web.memory.changes.open")}</button>}
        </ChangeItem>;
      })}</ol>
    </section>)}
    {data.changes.length > shown && <button type="button" className="text-button mem-more" onClick={() => setShown(shown + PAGE)}>
      {tr("web.memory.show_more", { count: Math.min(PAGE, data.changes.length - shown) })}
    </button>}
  </Drawer>;
}

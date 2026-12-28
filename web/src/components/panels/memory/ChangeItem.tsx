import { useState, type ReactNode } from "react";
import { ArrowCounterClockwise, CaretDown, CaretRight } from "@phosphor-icons/react";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import { changeSentence, fieldValue, isLong } from "./changeText";
import { label, plainText, relativeTime } from "./labels";
import type { Change, ChangeField, RunAction } from "./types";

/** One change as a sentence; it opens to what was there before and after. */
export function ChangeItem({ projectId, change, run, children }: {
  projectId: string; change: Change; run: RunAction;
  /** Shown under the differences, such as the way to the memory itself. */
  children?: ReactNode;
}) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const note = /^revert #/.test(change.note) ? "" : change.note;
  const details = change.fields.length > 0 || Boolean(note) || Boolean(children);
  const summary = change.forgotten ? tr("web.memory.changes.forgotten") : plainText(change.summary);
  return <li className={`mem-change${change.reverted ? " reverted" : ""}`}>
    <div className="mem-change-head">
      <button type="button" className="mem-change-main" aria-expanded={details ? open : undefined} disabled={!details} onClick={() => setOpen(!open)}>
        <span className="mem-change-caret" aria-hidden="true">{details && (open ? <CaretDown size={12} /> : <CaretRight size={12} />)}</span>
        <span className="mem-change-text"><b>{changeSentence(tr, change)}</b>{summary && <small>{summary}</small>}</span>
      </button>
      <span className="mem-dim">{relativeTime(tr, change.at)}</span>
      {change.reverted && <span className="mem-flag">{tr("web.memory.changes.reverted")}</span>}
      {change.undoable && <button type="button" className="button mem-undo"
        onClick={() => { void run(() => api.revertMemoryChange(projectId, change.id)); }}>
        <ArrowCounterClockwise size={12} />{tr("web.memory.changes.undo")}
      </button>}
    </div>
    {open && <div className="mem-change-body">
      {change.fields.length > 0 && <dl className="mem-diff">
        {change.fields.map((field) => <FieldDiff key={field.name} field={field} compacted={change.action === "compact"} />)}
      </dl>}
      {note && <p className="mem-dim">{note}</p>}
      {children}
    </div>}
  </li>;
}

function FieldDiff({ field, compacted }: { field: ChangeField; compacted: boolean }) {
  const tr = useT();
  const before = fieldValue(tr, field.name, field.before);
  const after = fieldValue(tr, field.name, field.after);
  if (compacted && field.name === "outcome") {
    return <><dt>{tr("web.memory.changes.original")}</dt><dd className="mem-diff-long"><span>{before}</span></dd></>;
  }
  return <>
    <dt>{label(tr, "web.memory.field", field.name)}</dt>
    {isLong(field)
      ? <dd className="mem-diff-long"><del>{before}</del><ins>{after}</ins></dd>
      : <dd><span className="mem-diff-old">{before}</span><span className="mem-diff-arrow">→</span><span>{after}</span></dd>}
  </>;
}

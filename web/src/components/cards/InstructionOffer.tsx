import { ArrowCounterClockwise, Check } from "@phosphor-icons/react";
import { useContext, useMemo, useState } from "react";
import { WorksContext } from "../../app/useWorks";
import { useT } from "../../i18n";
import { parseDiff } from "../code/diff";
import { computeWordDiff, renderDiffLine } from "../code/wordDiff";
import { changed, changedLines, unchanged, type InstructionChange } from "../works/instructionChange";
import { WorkIcon } from "../works/WorkIcon";
import { asRecord, textOf } from "./values";

/** The change a call proposes, or null when it is another call or has no answer yet. */
export function proposedChange(name: string | undefined, data: unknown): InstructionChange | null {
  const result = name === "suggest_instructions" ? asRecord(data) : null;
  const work = textOf(result?.work);
  if (!result || !work) return null;
  return { work, old: textOf(result.old), new: textOf(result.new) };
}

/** The agent's instructions as it would have them from now on. Only a click changes them, and another takes it back. */
export function InstructionOffer({ change, callId, enter }: {
  change: InstructionChange; callId?: string; enter?: boolean;
}) {
  const tr = useT();
  const works = useContext(WorksContext);
  const [busy, setBusy] = useState(false);
  // What stood there before the click, so that taking it back restores it to the letter.
  const [kept, setKept] = useState<{ before: string; after: string }>();
  const work = works?.find(change.work);
  const now = work?.instructions ?? "";
  const next = work ? changed(now, change) : null;
  const reverted = kept?.after === now ? kept.before : unchanged(now, change);
  const before = work && next === null ? reverted : null;
  // Changed otherwise since: what was proposed is still there to read.
  const from = next === null ? before ?? change.old : now;
  const patch = changedLines(from, next ?? (before === null ? change.new : now));
  const put = async (instructions: string) => {
    if (!work) return;
    setBusy(true);
    await works?.save(work.id, { instructions });
    setBusy(false);
  };
  return <div className={`tl-indent${enter ? " enter" : ""}`} data-call-id={callId}>
    <section className="block-offer" aria-label={tr("web.rule.title")}>
      <header className="rule-head"><WorkIcon work={work} />
        <b>{tr(work ? "web.rule.of" : "web.rule.title", { name: work?.name ?? "" })}</b></header>
      <ChangedLines patch={patch} />
      <div className="block-offer-foot">
        {next !== null && <button type="button" className="button primary" disabled={busy}
          data-tip={tr("web.rule.keep_help")} onClick={() => { setKept({ before: now, after: next }); void put(next); }}>{tr("web.rule.keep")}</button>}
        {before !== null && <>
          <span className="block-offer-done" role="status"><Check size={13} weight="bold" aria-hidden="true" />
            {tr("web.rule.kept")}</span>
          <button type="button" className="text-button rule-undo" disabled={busy} onClick={() => { void put(before); }}>
            <ArrowCounterClockwise size={13} />{tr("web.rule.undo")}</button></>}
        {next === null && before === null && <span className="hint">
          {tr(work ? "web.rule.outdated" : "web.rule.gone")}</span>}
      </div>
    </section>
  </div>;
}

function ChangedLines({ patch }: { patch: string }) {
  // The dash of a list next to the sign would read as another sign.
  const lines = useMemo(() => parseDiff(patch).lines
    .map((line) => ({ ...line, content: line.content.replace(/^(\s*)- /, "$1• ") })), [patch]);
  const marks = useMemo(() => computeWordDiff(lines), [lines]);
  return <div className="rule-lines">
    {lines.map((line, index) => <p key={index} className={line.type}>
      <span aria-hidden="true">{line.type === "add" ? "+" : "−"}</span>
      <span>{renderDiffLine(line.content, undefined, marks.get(index), line.type)}</span></p>)}
  </div>;
}

import { ArrowCounterClockwise, Clock, Sparkle, X } from "@phosphor-icons/react";
import { useState, type FormEvent } from "react";
import type { WorkDrafts } from "../../app/useWorkDrafts";
import { useT } from "../../i18n";
import type { Work, WorkDraft, WorkPatch } from "../../types";
import { ChangedLines } from "../cards/ChangedLines";
import { BlockIcon } from "../panels/settings/blocks/BlockIcon";
import { SETUP_SECTION } from "../panels/settings/blocks/setup";
import type { Place } from "../panels/settings/entries";
import { changedLines } from "./instructionChange";

/** Why a drafted work is as it is, what is left for the user to say or do, and the place to have it changed. */
export function DraftNotes({ work, drafts, openSection, onRefine, onSchedule }: {
  work: Work; drafts: WorkDrafts; openSection: (section: Place) => void;
  onRefine: (wish: string) => Promise<boolean>;
  /** Opens the form for a time; missing without a project. */
  onSchedule?: () => void;
}) {
  const tr = useT();
  const found = drafts.of(work.id);
  if (!found) return null;
  const { reasons, when, questions, work: made } = found.draft;
  // A block that was taken off since needs no reason, and one that was set up since is a click away.
  const shown = reasons.filter(({ id, ready }) => !ready || work.blocks?.includes(id));
  const refined = Boolean(found.last);
  const title = tr(refined ? "web.work.refined" : "web.work.drafted");
  return <section className="draft-notes" aria-label={title}>
    <header><h2>{title}</h2>
      {work.instructions === made.instructions && <button type="button" className="text-button"
        data-tip={refined ? undefined : tr("web.work.draft_undo_help")} onClick={() => { void drafts.undo(work.id); }}>
        <ArrowCounterClockwise size={13} />{tr(refined ? "web.rule.undo" : "web.work.draft_undo")}</button>}
      <button type="button" className="icon-button" aria-label={tr("web.work.draft_close")}
        data-tip={tr("web.work.draft_close")} onClick={() => drafts.forget(work.id)}><X size={13} /></button>
    </header>
    {refined && <Changed before={found.before} made={made} />}
    <ul>
      {!reasons.length && <li>{tr("web.work.draft_no_blocks")}</li>}
      {shown.map(({ id, why, ready }) => {
        const setup = SETUP_SECTION[id];
        return <li key={id}><BlockIcon id={id} size={14} /><b>{tr(`web.block.${id}`)}</b><span>{why}</span>
          {!ready && setup && !work.blocks?.includes(id) && <button type="button" className="button sbtn" onClick={() => openSection(setup)}>
            {tr("web.blocks.set_up")}</button>}
        </li>;
      })}
      {when && <li><Clock size={14} /><b>{tr("web.work.schedules")}</b><span>{when}</span>
        {onSchedule && <button type="button" className="button sbtn" onClick={onSchedule}>
          {tr("web.work.schedule_add")}</button>}</li>}
    </ul>
    <Refine key={questions.join()} questions={questions} busy={drafts.busy(work.id)} onRefine={onRefine} />
  </section>;
}

/** The blocks that came and went, and the lines of the instructions. */
function Changed({ before, made }: { before: WorkPatch; made: WorkDraft["work"] }) {
  const tr = useT();
  const had = before.blocks ?? [];
  const names = (sign: string, ids: string[]) => ids.map((id) => `${sign}${tr(`web.block.${id}`)}`);
  const moved = [
    ...names("+", made.blocks.filter((id) => !had.includes(id))), ...names("−", had.filter((id) => !made.blocks.includes(id))),
  ];
  const old = before.instructions ?? "";
  return <div className="draft-changed">
    {moved.length > 0 && <p>{moved.join("  ")}</p>}
    {old !== made.instructions && <ChangedLines patch={changedLines(old, made.instructions)} />}
    {!moved.length && old === made.instructions && <p className="hint">{tr("web.work.refined_nothing")}</p>}
  </div>;
}

/** Its open questions, answered where they stand, and a line for anything else. All of it goes to the model at once. */
function Refine({ questions, busy, onRefine }: {
  questions: string[]; busy: boolean; onRefine: (wish: string) => Promise<boolean>;
}) {
  const tr = useT();
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [more, setMore] = useState("");
  const said = [
    ...questions.filter((question) => answers[question]?.trim())
      .map((question) => `${question}\n→ ${answers[question].trim()}`),
    ...(more.trim() ? [more.trim()] : []),
  ].join("\n\n");
  const send = (event: FormEvent) => {
    event.preventDefault();
    if (!said || busy) return;
    void onRefine(said).then((done) => { if (done) { setAnswers({}); setMore(""); } });
  };
  return <form className="draft-refine" onSubmit={send}>
    {questions.map((question) => <label key={question}><span>{question}</span>
      <input value={answers[question] ?? ""} maxLength={500} placeholder={tr("web.work.draft_question")}
        readOnly={busy} onChange={(event) => setAnswers({ ...answers, [question]: event.target.value })} /></label>)}
    <div>
      <input value={more} maxLength={2_000} readOnly={busy} aria-label={tr("web.work.refine")}
        placeholder={tr("web.work.refine_hint")} onChange={(event) => setMore(event.target.value)} />
      <button type="submit" className="button" disabled={!said || busy}>
        {busy ? <span className="spin" aria-hidden="true" /> : <Sparkle size={14} />}{tr("web.work.refine_do")}</button>
    </div>
  </form>;
}

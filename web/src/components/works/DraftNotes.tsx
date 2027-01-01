import { ArrowCounterClockwise, Clock, Sparkle } from "@phosphor-icons/react";
import { useState, type FormEvent } from "react";
import { firstSchedule, type WorkDrafts } from "../../app/useWorkDrafts";
import { useT } from "../../i18n";
import type { Work, WorkDraft, WorkPatch } from "../../types";
import { ChangedLines } from "../cards/ChangedLines";
import { BlockIcon } from "../panels/settings/blocks/BlockIcon";
import { SETUP_SECTION } from "../panels/settings/blocks/setup";
import { Switch } from "../panels/capability";
import { describeTrigger } from "../panels/trigger";
import type { Place } from "../panels/settings/entries";
import { changedLines } from "./instructionChange";
import { useDraftText } from "./useDraftText";

/** What a model wrote for a new work, when it starts by itself, and the place to have it changed.
    The blocks that it chose stand on the board below. */
export function DraftNotes({ work, drafts, save, openSection, onRefine, timeless }: {
  /** Outside of every project nothing starts by itself. */
  timeless: boolean;
  work: Work; drafts: WorkDrafts; save: (values: WorkPatch) => void; openSection: (section: Place) => void;
  onRefine: (wish: string) => Promise<boolean>;
}) {
  const tr = useT();
  const found = drafts.of(work.id);
  if (!found) return null;
  const { reasons, when, questions, work: made } = found.draft;
  const waiting = reasons.filter(({ id, ready }) => !ready && SETUP_SECTION[id] && !work.blocks?.includes(id));
  const schedule = timeless ? undefined : firstSchedule(work, found);
  const refined = Boolean(found.last);
  const title = tr(refined ? "web.work.refined" : "web.work.drafted");
  return <section className="draft-notes" aria-label={title}>
    <header><h2>{title}</h2>
      {work.instructions === made.instructions && <button type="button" className="text-button"
        data-tip={refined ? undefined : tr("web.work.draft_undo_help")} onClick={() => { void drafts.undo(work.id); }}>
        <ArrowCounterClockwise size={13} />{tr(refined ? "web.rule.undo" : "web.work.draft_undo")}</button>}
    </header>
    {refined && <Changed before={found.before} made={made} />}
    <Written key={`${made.instructions}-${String(refined)}`} work={work} save={save} />
    {(waiting.length > 0 || schedule) && <ul>
      {schedule && <li><Clock size={14} /><b>{tr("web.work.schedules")}</b>
        <span>{schedule.trigger ? describeTrigger(schedule.trigger, tr) : tr("web.work.draft_time_open", { when })}</span>
        <Switch compact label={tr("web.work.schedules")} checked={found.timed}
          onChange={(timed) => drafts.time(work.id, timed)} /></li>}
      {waiting.map(({ id, why }) => <li key={id}><BlockIcon id={id} size={14} /><b>{tr(`web.block.${id}`)}</b><span>{why}</span>
        <button type="button" className="button sbtn" onClick={() => openSection(SETUP_SECTION[id])}>
          {tr("web.blocks.set_up")}</button></li>)}
    </ul>}
    <Refine key={questions.join()} questions={questions} busy={drafts.busy(work.id)} onRefine={onRefine} />
  </section>;
}

/** The instructions, whole and to be changed where they stand. */
function Written({ work, save }: { work: Work; save: (values: WorkPatch) => void }) {
  const tr = useT();
  const text = useDraftText(work.instructions, (instructions) => save({ instructions }));
  return <textarea {...text} className="draft-text" rows={4} maxLength={20_000} aria-label={tr("web.block.instructions")} />;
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

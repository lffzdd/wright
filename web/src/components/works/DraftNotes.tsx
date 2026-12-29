import { ArrowCounterClockwise, Clock, Question, X } from "@phosphor-icons/react";
import type { WorkDrafts } from "../../app/useWorkDrafts";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { BlockIcon } from "../panels/settings/blocks/BlockIcon";
import { SETUP_SECTION } from "../panels/settings/blocks/setup";
import type { SectionId } from "../panels/settings/entries";

/** Why a drafted work is as it is, and what is left for the user to do. */
export function DraftNotes({ work, drafts, openSection, onSchedule }: {
  work: Work; drafts: WorkDrafts; openSection: (section: SectionId) => void;
  /** Opens the form for a time; missing without a project. */
  onSchedule?: () => void;
}) {
  const tr = useT();
  const found = drafts.of(work.id);
  if (!found) return null;
  const { reasons, when, questions, work: made } = found.draft;
  // A block that was taken off since needs no reason, and one that was set up since is a click away.
  const shown = reasons.filter(({ id, ready }) => !ready || work.blocks?.includes(id));
  return <section className="draft-notes" aria-label={tr("web.work.drafted")}>
    <header><h2>{tr("web.work.drafted")}</h2>
      {work.instructions === made.instructions && <button type="button" className="text-button"
        data-tip={tr("web.work.draft_undo_help")} onClick={() => { void drafts.undo(work.id); }}>
        <ArrowCounterClockwise size={13} />{tr("web.work.draft_undo")}</button>}
      <button type="button" className="icon-button" aria-label={tr("web.work.draft_close")}
        data-tip={tr("web.work.draft_close")} onClick={() => drafts.forget(work.id)}><X size={13} /></button>
    </header>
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
      {questions.map((question) => <li key={question}><Question size={14} /><b>{tr("web.work.draft_question")}</b>
        <span>{question}</span></li>)}
    </ul>
  </section>;
}

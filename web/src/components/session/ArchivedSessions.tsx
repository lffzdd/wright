import { ArrowCounterClockwise, CaretRight, Trash } from "@phosphor-icons/react";
import { useState } from "react";
import { useT } from "../../i18n";
import { useArchivedSessions } from "../../app/useArchivedSessions";
import type { SessionSummary } from "../../types";
import { rowTime, sessionTitle } from "./session";

/** Folded list of archived sessions under the sidebar, each with Restore and Delete. */
export function ArchivedSessions({ projectId, changed, actions, onError }: {
  /** Only this project's archive; all projects when unset. */
  projectId?: string;
  changed: unknown;
  actions: {
    selectSession: (session: SessionSummary) => void;
    restoreSession: (session: SessionSummary) => Promise<void>;
    deleteSession: (session: SessionSummary) => Promise<boolean>;
  };
  onError: (reason: unknown) => void;
}) {
  const tr = useT();
  const onOpen = actions.selectSession;
  const onRestore = (session: SessionSummary) => { actions.restoreSession(session).catch(onError); };
  const onDelete = (session: SessionSummary) => { actions.deleteSession(session).catch(onError); };
  const [open, setOpen] = useState(false);
  const { items, error } = useArchivedSessions(open, changed);
  const shown = projectId ? items.filter((item) => !item.project_id || item.project_id === projectId) : items;
  return <section className="sb-section sb-archived" aria-label={tr("web.archived_sessions")}>
    <button type="button" className="text-button sb-archived-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
      <CaretRight size={11} className={open ? "is-open" : undefined} />
      <span>{tr("web.archived_sessions")}</span>
    </button>
    {open && error && <p className="sb-empty">{error}</p>}
    {open && !error && !shown.length && <p className="sb-empty">{tr("web.no_archived_sessions")}</p>}
    {open && shown.map((session) => {
      const title = sessionTitle(session, tr);
      return <div className="session-entry archived" key={session.session_id}>
        <button type="button" className="session-row sess" title={title} onClick={() => onOpen(session)}>
          <span className="recent-mark sdot" aria-hidden="true" />
          <span className="s-main">
            <span className="session-title s-title">{title}</span>
            <span className="session-meta s-sub"><span className="st-label">{rowTime(session.talked_at)}</span></span>
          </span>
        </button>
        <span className="session-actions s-more archived-actions">
          <button type="button" className="icon-button" aria-label={tr("web.restore_session", { label: title })}
            title={tr("web.restore")} onClick={() => onRestore(session)}><ArrowCounterClockwise size={13} /></button>
          <button type="button" className="icon-button" aria-label={tr("web.delete_session_named", { label: title })}
            title={tr("web.delete_session")} onClick={() => onDelete(session)}><Trash size={13} /></button>
        </span>
      </div>;
    })}
  </section>;
}

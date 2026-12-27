import { useT } from "../../i18n";

/** Stands where the message box was: the session's directory is gone, so it can only be read. */
export function GoneNotice({ onNewSession }: { onNewSession: () => void }) {
  const tr = useT();
  return <div className="gone-notice" role="status">
    <span>{tr("web.history_unavailable")}</span>
    <button type="button" className="button sm" onClick={onNewSession}>{tr("web.history_start_new")}</button>
  </div>;
}

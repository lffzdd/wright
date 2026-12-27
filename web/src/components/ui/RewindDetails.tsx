import { Warning } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import type { RewindDisplay } from "../session/session";

/** Structured summary of files and command side-effects affected by rewinding a turn. */
export function RewindDetails({ display }: { display: RewindDisplay }) {
  const tr = useT();
  return <div className="rewind-details">
    <p className="rewind-help">{tr("web.rewind_help")}</p>
    {display.restored.length > 0 && <div className="rewind-section">
      <div className="rewind-section-title">{tr("web.rewind_restored")}</div>
      <ul className="rewind-list">
        {display.restored.map((file) => <li key={`${file.action}:${file.path}`} className="rewind-row">
          <span className={`rewind-badge ${file.action === "delete" ? "delete" : "restore"}`}>
            {tr(file.action === "delete" ? "web.rewind_badge.delete" : "web.rewind_badge.restore")}
          </span>
          <div className="rewind-row-body">
            <code className="rewind-path">{file.path}</code>
            {file.during && <small className="rewind-reason">{tr("web.rewind_during", { command: file.during }).trim()}</small>}
          </div>
        </li>)}
      </ul>
      {display.hasDuring && <p className="rewind-note">{tr("web.rewind_yours")}</p>}
    </div>}
    {display.blocked.length > 0 && <div className="rewind-section">
      <div className="rewind-section-title">{tr("web.rewind_left")}</div>
      <ul className="rewind-list">
        {display.blocked.map((file) => <li key={`blocked:${file.path}`} className="rewind-row">
          <span className="rewind-badge blocked">{tr("web.rewind_badge.blocked")}</span>
          <div className="rewind-row-body">
            <code className="rewind-path">{file.path}</code>
            {file.reason && <small className="rewind-reason">{file.reason}</small>}
          </div>
        </li>)}
      </ul>
    </div>}
    {display.shell && <p className="rewind-warn">
      <Warning size={14} weight="fill" aria-hidden="true" />
      <span>{tr("web.rewind_shell")}</span>
    </p>}
  </div>;
}

export function rewindDetailsNode(display: RewindDisplay) {
  return <RewindDetails display={display} />;
}

import { ListMagnifyingGlass, X } from "@phosphor-icons/react";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useT } from "../../i18n";
import { RequestHistoryDialog } from "../inspector/RequestHistoryDialog";
import { Icon } from "../ui/Icon";
import { useSubagentScope, type SubagentInfo } from "./subagentIndex";
import { knownStatus, StopSubagent, SubagentBody, subagentProgress, tone } from "./SubagentProgress";
import { useSubagentTimeline } from "./useSubagentTimeline";

/** One subagent on its own, beside the conversation: its steps in full width, its requests, and stop. */
export function SubagentSheet({ agent, onClose }: { agent: SubagentInfo; onClose: () => void }) {
  const tr = useT();
  const scope = useSubagentScope();
  const { data, failed } = useSubagentTimeline(agent, true);
  const [requests, setRequests] = useState(false);
  const sheet = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const previous = document.activeElement;
    sheet.current?.focus();
    return () => { if (previous instanceof HTMLElement) previous.focus(); };
  }, []);
  const status = knownStatus(agent.status);
  const progress = subagentProgress(agent, tr);
  const failedRun = status !== "running" && status !== "completed";
  // Requests are read from the open session's log; a saved session's are not served.
  const requestIds = scope?.open ? data?.requests ?? [] : [];
  return createPortal(<div className="subagent-sheet-backdrop" onPointerDown={(event) => {
    if (event.target === event.currentTarget) onClose();
  }}>
    <div className="subagent-sheet" role="dialog" aria-modal="true" aria-labelledby={`sheet-${agent.task_id}`}
      tabIndex={-1} ref={sheet} data-status={tone(status)}
      onKeyDown={(event) => {
        if (event.key !== "Escape" || requests) return;
        event.preventDefault();
        event.stopPropagation();
        onClose();
      }}>
      <header className="subagent-sheet-head">
        <Icon name="sparkle" size={14} className="subagent-icon" />
        <h2 id={`sheet-${agent.task_id}`} className="subagent-sheet-title" title={agent.task}>
          {agent.task || agent.task_id}
        </h2>
        <span className={`subagent-status${failedRun ? " fail-pill" : ""}`}>{tr(`web.subagent.status.${status}`)}</span>
        <StopSubagent agent={agent} />
        {requestIds.length > 0 && <button type="button" className="icon-button subagent-action"
          aria-label={tr("web.subagent.requests")} title={tr("web.subagent.requests")} onClick={() => setRequests(true)}>
          <ListMagnifyingGlass size={14} aria-hidden="true" />
        </button>}
        <button type="button" className="icon-button subagent-action" aria-label={tr("web.subagent.close")}
          title={tr("web.subagent.close")} onClick={onClose}>
          <X size={14} aria-hidden="true" />
        </button>
      </header>
      {progress && <p className="subagent-meta subagent-sheet-meta">{progress}</p>}
      {failedRun && agent.error && <p className="subagent-error subagent-sheet-meta" role="status">{agent.error}</p>}
      <div className="subagent-sheet-body">
        <SubagentBody agent={agent} items={data?.items ?? null} />
        {failed && !data && <p className="hint" role="status">{tr("web.subagent.load_failed")}</p>}
      </div>
    </div>
    {requests && scope && <RequestHistoryDialog sessionId={scope.sessionId} requestIds={requestIds}
      onClose={() => setRequests(false)} />}
  </div>, document.body);
}

import { useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { SubagentMerge } from "../../types";
import type { SubagentInfo } from "../timeline/subagentIndex";
import { isImeComposing } from "../ui/keyboard";
import { errorText } from "./useChangeListing";

const FILES_SHOWN = 8;

/** Tells one subagent more: a running one reads it after its step, one that ended goes on. */
export function SubagentMessage({ agent, sessionId, onSent }: {
  agent: SubagentInfo; sessionId: string; onSent: (text: string) => void;
}) {
  const tr = useT();
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const running = agent.status === "running";
  const send = () => {
    const said = text.trim();
    if (!said || sending) return;
    setSending(true);
    setError("");
    api.messageSubagent(sessionId, agent.task_id, said)
      .then(() => { setText(""); onSent(said); })
      .catch((reason) => setError(errorText(reason)))
      .finally(() => setSending(false));
  };
  return <form className="subagent-message" onSubmit={(event) => { event.preventDefault(); send(); }}>
    {error && <p className="subagent-message-error" role="alert">{error}</p>}
    <textarea rows={1} value={text} readOnly={sending} aria-label={tr("web.subagent.message")}
      placeholder={tr(running ? "web.subagent.message_running" : "web.subagent.message_ended")}
      onChange={(event) => setText(event.target.value)}
      onKeyDown={(event) => {
        if (event.key !== "Enter" || event.shiftKey || isImeComposing(event)) return;
        event.preventDefault();
        send();
      }} />
    <button type="submit" className="button primary" disabled={sending || !text.trim()}>{tr("web.send")}</button>
  </form>;
}

/** What it changed in its own directory, until that is in the project. */
export function SubagentChanges({ agent, sessionId, canMerge, onAsk }: {
  agent: SubagentInfo; sessionId: string; canMerge: boolean;
  /** Puts a request into the composer. */
  onAsk?: (text: string) => void;
}) {
  const tr = useT();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [outcome, setOutcome] = useState<SubagentMerge | null>(null);
  const [mergedRound, setMergedRound] = useState(0);
  const files = agent.changed_files;
  if (!agent.worktree && outcome?.applied && agent.rounds === mergedRound) {
    return <p className="subagent-merged" role="status">
      {tr("web.subagent.merged", { count: outcome.merged_files.length })}</p>;
  }
  if (!agent.worktree || !files.length) return null;
  const merge = () => {
    setBusy(true);
    setError("");
    api.mergeSubagent(sessionId, agent.task_id)
      .then((result) => { setOutcome(result); setMergedRound(agent.rounds); })
      .catch((reason) => setError(errorText(reason)))
      .finally(() => setBusy(false));
  };
  const conflicts = outcome && !outcome.applied ? outcome.conflicts : [];
  const reasons = new Map(conflicts.map((item) => [item.file, tr(`web.subagent.conflict.${item.kind}`)]));
  // Files in conflict first: they are what has to be looked at.
  const listed = [...files].sort((a, b) => Number(reasons.has(b)) - Number(reasons.has(a)));
  const shown = listed.slice(0, Math.max(FILES_SHOWN, reasons.size));
  const count = tr(files.length === 1 ? "web.subagent.unmerged_one" : "web.subagent.unmerged", { count: files.length });
  return <section className="subagent-changes">
    <div className="subagent-changes-head">
      <h4>{count}</h4>
      {canMerge && !conflicts.length && <button type="button" className="button sm" disabled={busy} onClick={merge}>
        {tr(busy ? "web.subagent.merging" : "web.subagent.merge")}</button>}
      {conflicts.length > 0 && onAsk && <button type="button" className="button sm"
        onClick={() => onAsk(tr("web.subagent.merge_request", { id: agent.task_id }))}>
        {tr("web.subagent.merge_ask")}</button>}
    </div>
    {conflicts.length > 0 && <p role="status">{tr("web.subagent.conflicts", { count: conflicts.length })}</p>}
    {error && <p className="subagent-message-error" role="alert">{error}</p>}
    <ul>
      {shown.map((file) => <li key={file} data-conflict={reasons.has(file) || undefined}>
        <span className="mono" title={file}>{file}</span>{reasons.has(file) && <span>{reasons.get(file)}</span>}
      </li>)}
      {listed.length > shown.length && <li>{tr("web.subagent.more_files", { count: listed.length - shown.length })}</li>}
    </ul>
  </section>;
}

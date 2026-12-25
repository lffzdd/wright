import type { ReactNode } from "react";
import { useState } from "react";

/** Asks once about something a repository brings along. The answer is kept for the project. */
export function ApprovalBar({ icon, question, rows, approve, refuse, answer }: {
  icon: ReactNode;
  question: string;
  rows: { key: string; text: string }[];
  approve: string;
  refuse: string;
  answer: (approved: boolean) => Promise<unknown>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const send = async (approved: boolean) => {
    setBusy(true); setError("");
    try {
      await answer(approved);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };
  return <div className="project-approval runbar" role="group" aria-label={question}>
    {icon}
    <div className="project-approval-text">
      <span>{question}</span>
      {rows.map((row) => <code key={row.key} title={row.text}>{row.text}</code>)}
      {error && <span className="form-error" role="alert">{error}</span>}
    </div>
    <button type="button" className="button" disabled={busy} onClick={() => { void send(false); }}>{refuse}</button>
    <button type="button" className="button primary" disabled={busy} onClick={() => { void send(true); }}>{approve}</button>
  </div>;
}

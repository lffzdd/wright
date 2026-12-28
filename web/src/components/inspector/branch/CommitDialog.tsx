import { useEffect, useEffectEvent, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useWake } from "../wake";
import { useT } from "../../../i18n";
import { isImeComposing, trapTabKey, useRestoreFocus } from "../../ui/keyboard";
import { branchApi } from "./branchApi";

/** The message for what is left to commit, before it is pushed. The small model writes one meanwhile. */
export function CommitDialog({ sessionId, title, count, commit, close }: {
  sessionId: string;
  /** Stands in when no message could be written. */
  title: string;
  count: number;
  commit: (message: string) => void;
  close: () => void;
}) {
  const tr = useT();
  const wake = useWake();
  const box = useRef<HTMLFormElement>(null);
  useRestoreFocus();
  // Null until the person types or a message has been written: what they typed stays.
  const [message, setMessage] = useState<string | null>(null);
  const ask = useEffectEvent(async () => { await wake(); return branchApi.message(sessionId); });
  useEffect(() => {
    let gone = false;
    const suggest = (text: string) => { if (!gone) setMessage((now) => now ?? text); };
    ask().then((value) => suggest(value.message)).catch(() => suggest(title));
    return () => { gone = true; };
  }, [sessionId, title]);
  const send = () => { if (message?.trim()) commit(message.trim()); };
  return createPortal(<div className="small-dialog-backdrop">
    <form ref={box} className="small-dialog worktree-dialog branch-dialog" role="dialog" aria-modal="true"
      aria-labelledby="commit-title" onSubmit={(event) => { event.preventDefault(); send(); }}
      onKeyDown={(event) => {
        if (isImeComposing(event)) return;
        trapTabKey(box.current, event);
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
        if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) { event.preventDefault(); send(); }
      }}>
      <h2 id="commit-title">{tr("web.branch.commit_push_title", { count })}</h2>
      <label><span>{tr("web.branch.commit_message")}</span>
        <textarea autoFocus rows={3} value={message ?? ""} placeholder={tr("web.branch.writing")}
          onChange={(event) => setMessage(event.target.value)} /></label>
      <div className="small-dialog-actions">
        <button type="button" className="button" onClick={close}>{tr("web.cancel")}</button>
        <button type="submit" className="button primary" disabled={!message?.trim()}>
          {tr("web.branch.commit_push")}</button>
      </div>
    </form>
  </div>, document.body);
}

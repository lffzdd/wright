import { Sparkle } from "@phosphor-icons/react";
import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useWake } from "../wake";
import { useT } from "../../../i18n";
import { isImeComposing, trapTabKey, useRestoreFocus } from "../../ui/keyboard";
import { branchApi, type BranchState } from "./branchApi";

const reasonOf = (reason: unknown) => reason instanceof Error ? reason.message : String(reason);

/** Title and description of a new pull request. Opening it also commits what is left, if wanted, and pushes. */
export function PublishDialog({ sessionId, state, done, close }: {
  sessionId: string;
  state: BranchState;
  done: (opened: { number: number; url: string; title: string; draft: boolean; base: string }) => void;
  close: () => void;
}) {
  const tr = useT();
  const wake = useWake();
  const box = useRef<HTMLFormElement>(null);
  useRestoreFocus();
  const subjects = state.subjects ?? [];
  const uncommitted = state.uncommitted ?? 0;
  const [title, setTitle] = useState(subjects.length === 1 ? subjects[0] : state.title ?? "");
  const [body, setBody] = useState(state.template || (subjects.length > 1 ? subjects.map((line) => `- ${line}`).join("\n") : ""));
  const [draft, setDraft] = useState(false);
  const [include, setInclude] = useState(true);
  const [busy, setBusy] = useState<"" | "text" | "open">("");
  const [error, setError] = useState("");
  const nothing = !(state.commits ?? 0) && !(include && uncommitted);
  const write = async () => {
    setBusy("text"); setError("");
    try {
      await wake();
      const text = await branchApi.text(sessionId);
      setTitle(text.title); setBody(text.body);
    } catch (reason) { setError(reasonOf(reason)); }
    setBusy("");
  };
  const open = async () => {
    if (busy || nothing || !title.trim()) return;
    setBusy("open"); setError("");
    try {
      await wake();
      const { number, url } = await branchApi.open(sessionId, {
        title: title.trim(), body, draft, include_uncommitted: include && uncommitted > 0,
      });
      done({ number, url, title: title.trim(), draft, base: state.base ?? "" });
    } catch (reason) {
      setError(reasonOf(reason));
      setBusy("");
    }
  };
  return createPortal(<div className="small-dialog-backdrop">
    <form ref={box} className="small-dialog worktree-dialog branch-dialog" role="dialog" aria-modal="true"
      aria-labelledby="publish-title" onSubmit={(event) => { event.preventDefault(); void open(); }}
      onKeyDown={(event) => {
        if (isImeComposing(event)) return;
        trapTabKey(box.current, event);
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
        if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) { event.preventDefault(); void open(); }
      }}>
      <div className="branch-dialog-head">
        <h2 id="publish-title">{tr("web.branch.create_pr")}</h2>
        <button type="button" className="button sm ghost" disabled={!!busy} onClick={() => void write()}>
          <Sparkle size={13} aria-hidden="true" />{tr(busy === "text" ? "web.branch.writing" : "web.branch.write_text")}</button>
      </div>
      <p className="mono branch-dialog-route">{state.branch} → {state.base}</p>
      <label><span>{tr("web.branch.title")}</span>
        <input autoFocus value={title} maxLength={256} disabled={busy === "text"}
          onChange={(event) => setTitle(event.target.value)} /></label>
      <label><span>{tr("web.branch.body")}</span>
        <textarea rows={8} value={body} disabled={busy === "text"} onChange={(event) => setBody(event.target.value)} /></label>
      {uncommitted > 0 && <label className="small-dialog-check">
        <input type="checkbox" checked={include} onChange={(event) => setInclude(event.target.checked)} />
        {tr("web.branch.include", { count: uncommitted })}</label>}
      <label className="small-dialog-check">
        <input type="checkbox" checked={draft} onChange={(event) => setDraft(event.target.checked)} />
        {tr("web.branch.draft")}</label>
      {nothing && <span className="hint">{tr("web.branch.nothing")}</span>}
      {error && <p className="settings-problem" role="alert">{error}</p>}
      <div className="small-dialog-actions">
        <button type="button" className="button" onClick={close}>{tr("web.cancel")}</button>
        <button type="submit" className="button primary" disabled={!!busy || nothing || !title.trim()}>
          {tr(busy === "open" ? "web.branch.creating" : "web.branch.create")}</button>
      </div>
    </form>
  </div>, document.body);
}

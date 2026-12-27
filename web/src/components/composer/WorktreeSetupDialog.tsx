import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useT } from "../../i18n";
import type { WorktreeSetupView } from "../../types";
import { isImeComposing, trapTabKey, useRestoreFocus } from "../ui/keyboard";
import type { WorktreeSetup } from "./useWorktreeSetup";

const linesOf = (text: string) => text.split("\n").map((line) => line.trim()).filter(Boolean);

/** What every new worktree of this project gets: ignored files, then commands. */
export function WorktreeSetupDialog({ view, save, close }: {
  view: WorktreeSetupView; save: WorktreeSetup["save"]; close: () => void;
}) {
  const tr = useT();
  const box = useRef<HTMLFormElement>(null);
  useRestoreFocus();
  const [patterns, setPatterns] = useState(view.patterns.join("\n"));
  const [commands, setCommands] = useState(view.commands.join("\n"));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(view.problem);
  const submit = async () => {
    setBusy(true); setError("");
    try {
      await save(linesOf(commands), linesOf(patterns));
      close();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      setBusy(false);
    }
  };
  const more = view.files_total - view.files.length;
  const now = [...view.files, ...(more > 0 ? [tr("web.worktree.more", { count: more })] : [])].join(tr("web.worktree.comma"));
  return createPortal(<div className="small-dialog-backdrop"
    onPointerDown={(event) => { if (event.target === event.currentTarget) close(); }}>
    <form ref={box} className="small-dialog worktree-dialog" role="dialog" aria-modal="true" aria-labelledby="worktree-dialog-title"
      onSubmit={(event) => { event.preventDefault(); void submit(); }}
      onKeyDown={(event) => {
        if (isImeComposing(event)) return;
        trapTabKey(box.current, event);
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
      }}>
      <h2 id="worktree-dialog-title">{tr("web.worktree.setup_title")}</h2>
      <label><span>{tr("web.worktree.patterns")}</span>
        <textarea className="mono" rows={3} autoFocus spellCheck={false} value={patterns} placeholder=".env*"
          onChange={(event) => setPatterns(event.target.value)} /></label>
      {now && <span className="hint">{tr("web.worktree.copies", { files: now })}</span>}
      <label><span>{tr("web.worktree.commands")}</span>
        <textarea className="mono" rows={3} spellCheck={false} value={commands} placeholder="npm install"
          onChange={(event) => setCommands(event.target.value)} /></label>
      <span className="hint">{tr("web.worktree.saved_in")}</span>
      {error && <p className="settings-problem" role="alert">{error}</p>}
      <div className="small-dialog-actions">
        <button type="button" className="button" onClick={close}>{tr("web.cancel")}</button>
        <button type="submit" className="button primary" disabled={busy}>{tr("web.worktree.save")}</button>
      </div>
    </form>
  </div>, document.body);
}

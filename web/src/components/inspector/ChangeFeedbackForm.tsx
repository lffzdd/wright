import { useState } from "react";
import { useT } from "../../i18n";
import type { DiffFeedbackLine } from "../code/DiffViewer";
import { isImeComposing } from "../ui/keyboard";

const lineNumberOf = (line?: DiffFeedbackLine) => line?.side === "old" ? line.oldLine : line?.newLine;

/**
 * A review comment on a changed file, or on one line of its diff. It sends
 * the agent a message that quotes the line, so the comment stands on its own.
 * Remount it (by key) for another line: the draft text belongs to one target.
 */
export function ChangeFeedbackForm({ path, line, scope, onSubmit, onCancel }: {
  path: string;
  line?: DiffFeedbackLine;
  /** The listing the file is in, named for the agent. */
  scope: string;
  onSubmit: (message: string) => void;
  onCancel: () => void;
}) {
  const tr = useT();
  const [text, setText] = useState("");
  const lineNumber = lineNumberOf(line);
  const submit = () => {
    if (!text.trim()) return;
    const where = lineNumber != null ? `:${lineNumber} (${tr(`web.changes.${line?.side}`)})` : "";
    const context = line ? `\n> ${line.content.replace(/\n/g, "\n> ")}\n` : "\n";
    onSubmit(`${tr("web.changes.feedback_context", { scope })}\n${path}${where}${context}\n${text.trim()}`);
  };
  return <form className="changes-feedback" onSubmit={(event) => { event.preventDefault(); submit(); }}>
    <strong>{tr("web.changes.feedback_title", { path })}</strong>
    {line && <small>{tr("web.changes.feedback_line", { side: tr(`web.changes.${line.side}`), line: lineNumber ?? "" })}</small>}
    {line && <pre>{line.content}</pre>}
    <textarea autoFocus aria-label={tr("web.changes.feedback")} placeholder={tr("web.changes.feedback_placeholder")}
      value={text} onChange={(event) => setText(event.target.value)} rows={3}
      onKeyDown={(event) => {
        if (isImeComposing(event)) return;
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); onCancel(); }
        if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) { event.preventDefault(); submit(); }
      }} />
    <div className="changes-actions">
      <button type="submit" className="button primary" disabled={!text.trim()}>{tr("web.changes.add_feedback")}</button>
      <button type="button" className="text-button" onClick={onCancel}>{tr("web.changes.feedback_cancel")}</button>
    </div>
  </form>;
}

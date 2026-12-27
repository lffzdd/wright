import { useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { useT } from "../../i18n";
import { DialogCheck } from "../ui/dialogs";
import { isImeComposing } from "../ui/keyboard";
import type { MessageEdit } from "./messageEdit";

/** The text box a sent message becomes while it is rewritten. */
export function MessageEditor({ edit }: { edit: MessageEdit }) {
  const tr = useT();
  const [text, setText] = useState(edit.text);
  const box = useRef<HTMLTextAreaElement>(null);

  useLayoutEffect(() => {
    const node = box.current;
    if (!node) return;
    // A conversation that follows its end would scroll the box out of view again.
    node.dispatchEvent(new CustomEvent("tocjump", { bubbles: true }));
    node.focus();
    node.closest(".msg-row")?.scrollIntoView?.({ block: "nearest" });
    node.setSelectionRange(node.value.length, node.value.length);
  }, []);

  const send = () => { if (text.trim()) edit.settle(text); };
  const onKeyDown = (event: KeyboardEvent) => {
    if (isImeComposing(event)) return;
    if (event.key === "Escape") {
      event.preventDefault(); event.stopPropagation();
      edit.settle(null);
    }
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) { event.preventDefault(); send(); }
  };

  return <div className="msg-editor" onKeyDown={onKeyDown}>
    <textarea ref={box} value={text} rows={Math.min(12, text.split("\n").length)} aria-label={tr("web.edit_resend")}
      onChange={(event) => setText(event.target.value)} />
    {edit.body ? <div className="msg-editor-note">{edit.body}</div> : <p className="msg-editor-note">{edit.message}</p>}
    <div className="msg-editor-foot">
      {edit.check && <DialogCheck option={edit.check} />}
      <span className="msg-editor-actions">
        <button type="button" className="button ghost" onClick={() => edit.settle(null)}>{tr("web.cancel")}</button>
        <button type="button" className="button primary" disabled={!text.trim()} onClick={send}>{tr("web.resend")}</button>
      </span>
    </div>
  </div>;
}

import { useLayoutEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { useT } from "../../i18n";
import { MessageBox, type MessageBoxHandle } from "../composer/MessageBox";
import { DialogCheck } from "../ui/dialogs";
import { isImeComposing } from "../ui/keyboard";
import type { MessageEdit } from "./messageEdit";

/** The text box a sent message becomes while it is rewritten. */
export function MessageEditor({ edit }: { edit: MessageEdit }) {
  const tr = useT();
  const [text, setText] = useState(edit.text);
  const box = useRef<MessageBoxHandle>(null);
  const around = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const node = around.current;
    if (!node) return;
    // A conversation that follows its end would scroll the box out of view again.
    node.dispatchEvent(new CustomEvent("tocjump", { bubbles: true }));
    box.current?.focus();
    node.closest(".msg-row")?.scrollIntoView?.({ block: "nearest" });
  }, []);

  const send = () => { if (text.trim()) edit.settle(text); };
  const onKeyDown = (event: ReactKeyboardEvent) => {
    if (isImeComposing(event)) return;
    if (event.key === "Escape") {
      event.preventDefault(); event.stopPropagation();
      edit.settle(null);
    }
  };
  const onTextKey = (event: KeyboardEvent) => {
    const taken = event.key === "Enter" && (event.metaKey || event.ctrlKey);
    if (taken) send();
    return taken;
  };

  return <div ref={around} className="msg-editor" onKeyDown={onKeyDown}>
    <MessageBox ref={box} value={text} label={tr("web.edit_resend")} onChange={setText} onKeyDown={onTextKey} />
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

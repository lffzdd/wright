import { ArrowUp, Square } from "@phosphor-icons/react";
import { type FormEvent, type KeyboardEvent, useEffect, useLayoutEffect, useRef, useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { Aside } from "../../types";
import { MarkdownContent } from "../code/Markdown";
import { isImeComposing } from "../ui/keyboard";

const SUGGESTED = ["web.aside.suggest_now", "web.aside.suggest_why"] as const;
/** Closer to the end than this, the list follows the answer that is being written. */
const FOLLOW_PX = 48;

function AsideItem({ item }: { item: Aside }) {
  const tr = useT();
  const running = item.status === "running";
  return <li>
    <p className="aside-question">{item.question}</p>
    {item.answer && <div className="aside-answer"><MarkdownContent content={item.answer} /></div>}
    {running && !item.answer && <p className="hint" role="status">{tr("web.aside.thinking")}</p>}
    {item.status === "stopped" && <p className="hint">{tr("web.aside.stopped")}</p>}
    {item.status === "failed" && <p className="form-error" role="alert">
      {item.error_code ? tr(item.error_code, item.error_params) : item.error}</p>}
  </li>;
}

/**
 * A small conversation beside the main one. It sees what the main one holds, is not
 * written to it, and does not hold up the task.
 */
export function AsidePanel({ sessionId, asides }: { sessionId: string; asides: Aside[] }) {
  const tr = useT();
  const [question, setQuestion] = useState("");
  const [error, setError] = useState("");
  const list = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const follows = useRef(true);
  const running = asides.some((item) => item.status === "running");
  useEffect(() => { box.current?.focus(); }, []);
  useLayoutEffect(() => {
    if (list.current && follows.current) list.current.scrollTop = list.current.scrollHeight;
  }, [asides]);
  const report = (reason: unknown) => setError(reason instanceof Error ? reason.message : String(reason));
  const ask = (text: string) => {
    if (running || !text.trim()) return;
    setError("");
    setQuestion("");
    follows.current = true;
    api.askAside(sessionId, text.trim()).catch((reason) => {
      setQuestion((typed) => typed || text);
      report(reason);
    });
  };
  const onSubmit = (event: FormEvent) => { event.preventDefault(); ask(question); };
  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key !== "Enter" || event.shiftKey || isImeComposing(event.nativeEvent)) return;
    event.preventDefault();
    ask(question);
  };
  return <div className="aside-chat">
    <div className="aside-list" ref={list} onScroll={(event) => {
      const { scrollHeight, scrollTop, clientHeight } = event.currentTarget;
      follows.current = scrollHeight - scrollTop - clientHeight < FOLLOW_PX;
    }}>
      {asides.length === 0 && <div className="aside-intro">
        <p>{tr("web.aside.intro")}</p>
        {SUGGESTED.map((key) => <button key={key} type="button" className="button" onClick={() => ask(tr(key))}>
          {tr(key)}</button>)}
      </div>}
      {asides.length > 0 && <ol>{asides.map((item) => <AsideItem key={item.id} item={item} />)}</ol>}
    </div>
    {error && <p className="form-error" role="alert">{error}</p>}
    <form className="aside-box" onSubmit={onSubmit}>
      <textarea ref={box} rows={2} value={question} aria-label={tr("web.aside.placeholder")}
        placeholder={tr("web.aside.placeholder")} onChange={(event) => setQuestion(event.target.value)}
        onKeyDown={onKeyDown} />
      <div className="aside-actions">
        {asides.length > 0 && <button type="button" className="text-button"
          onClick={() => { api.clearAsides(sessionId).catch(report); }}>{tr("web.aside.clear")}</button>}
        {running
          ? <button type="button" className="icon-button aside-send" aria-label={tr("web.aside.stop")}
            title={tr("web.aside.stop")} onClick={() => { api.stopAside(sessionId).catch(report); }}>
            <Square size={11} weight="fill" /></button>
          : <button className="icon-button aside-send" aria-label={tr("web.aside.send")} title={tr("web.aside.send")}
            disabled={!question.trim()}><ArrowUp size={14} weight="bold" /></button>}
      </div>
    </form>
  </div>;
}

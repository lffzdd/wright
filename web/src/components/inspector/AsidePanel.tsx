import { ArrowUp, Check, Copy, Square } from "@phosphor-icons/react";
import { type FormEvent, type KeyboardEvent, useEffect, useLayoutEffect, useRef, useState } from "react";
import { api } from "../../api";
import { copyText } from "../../app/browser";
import { useT } from "../../i18n";
import type { Aside } from "../../types";
import { MarkdownContent } from "../code/Markdown";
import { isImeComposing } from "../ui/keyboard";

const SUGGESTED = ["web.aside.suggest_now", "web.aside.suggest_why"] as const;
/** Closer to the end than this, the list follows the answer that is being written. */
const FOLLOW_PX = 48;

function AsideItem({ item }: { item: Aside }) {
  const tr = useT();
  const [copied, setCopied] = useState(false);
  const timer = useRef<number | null>(null);
  useEffect(() => () => { if (timer.current !== null) window.clearTimeout(timer.current); }, []);
  const running = item.status === "running";
  const copyAnswer = () => {
    if (!item.answer) return;
    copyText(item.answer).then(() => {
      setCopied(true);
      if (timer.current !== null) window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => setCopied(false), 1800);
    }).catch(() => undefined);
  };
  return <li>
    <p className="aside-question">{item.question}</p>
    {item.answer && <div className="aside-answer">
      <MarkdownContent content={item.answer} />
      {!running && <div className="aside-answer-foot">
        <button type="button" className={`icon-button aside-copy${copied ? " copied" : ""}`}
          aria-label={tr(copied ? "web.copied" : "web.copy")} title={tr(copied ? "web.copied" : "web.copy")}
          onClick={copyAnswer}>
          {copied ? <Check size={13} /> : <Copy size={13} />}
        </button>
      </div>}
    </div>}
    {running && !item.answer && <p className="hint" role="status">{tr("web.aside.thinking")}</p>}
    {running && item.answer && <p className="hint aside-streaming" role="status">
      <span className="aside-dot" aria-hidden="true" />{tr("web.aside.thinking")}
    </p>}
    {item.status === "stopped" && <p className="hint">{tr("web.aside.stopped")}</p>}
    {item.status === "failed" && <p className="form-error" role="alert">
      {item.error_code ? tr(item.error_code, item.error_params) : item.error}</p>}
  </li>;
}

/**
 * A small conversation beside the main one. It sees what the main one holds, is not
 * written to it, and does not hold up the task.
 */
export function AsidePanel({
  sessionId, asides, active = true, takesFocus = true, focusRequest = 0, sendWithModifier = false,
}: {
  sessionId: string;
  asides: Aside[];
  /** Whether the aside pane is visible right now. */
  active?: boolean;
  /** False on reload restore so the main composer keeps the cursor. */
  takesFocus?: boolean;
  /** Incremented by the shortcut (Mod+;) to pull focus even when already mounted. */
  focusRequest?: number;
  sendWithModifier?: boolean;
}) {
  const tr = useT();
  const [question, setQuestion] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const submittingRef = useRef(false);
  const list = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const follows = useRef(true);
  const running = asides.some((item) => item.status === "running");
  const busy = running || submitting;
  useEffect(() => {
    if (active && takesFocus) box.current?.focus();
  }, [active, takesFocus, focusRequest]);
  useLayoutEffect(() => {
    if (list.current && follows.current) list.current.scrollTop = list.current.scrollHeight;
  }, [asides]);
  const report = (reason: unknown) => setError(reason instanceof Error ? reason.message : String(reason));
  const ask = (text: string) => {
    if (running || submittingRef.current || !text.trim()) return;
    submittingRef.current = true;
    setSubmitting(true);
    setError("");
    setQuestion("");
    follows.current = true;
    api.askAside(sessionId, text.trim()).catch((reason) => {
      setQuestion((typed) => typed || text);
      report(reason);
    }).finally(() => {
      submittingRef.current = false;
      setSubmitting(false);
    });
  };
  const onSubmit = (event: FormEvent) => { event.preventDefault(); ask(question); };
  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (isImeComposing(event.nativeEvent)) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      event.currentTarget.blur();
      return;
    }
    if (event.key !== "Enter" || event.shiftKey) return;
    if (sendWithModifier && !(event.metaKey || event.ctrlKey)) return;
    event.preventDefault();
    ask(question);
  };
  const placeholder = tr(busy ? "web.aside.busy_placeholder" : "web.aside.placeholder");
  return <div className="aside-chat">
    <div className="aside-list" ref={list} onScroll={(event) => {
      const { scrollHeight, scrollTop, clientHeight } = event.currentTarget;
      follows.current = scrollHeight - scrollTop - clientHeight < FOLLOW_PX;
    }}>
      {asides.length === 0 && <div className="aside-intro">
        <p>{tr("web.aside.intro")}</p>
        {SUGGESTED.map((key) => <button key={key} type="button" className="button" disabled={busy}
          onClick={() => ask(tr(key))}>{tr(key)}</button>)}
      </div>}
      {asides.length > 0 && <ol>{asides.map((item) => <AsideItem key={item.id} item={item} />)}</ol>}
    </div>
    {error && <p className="form-error" role="alert">{error}</p>}
    <form className="aside-box" onSubmit={onSubmit}>
      <textarea ref={box} rows={2} value={question} aria-label={tr("web.aside.placeholder")}
        placeholder={placeholder} onChange={(event) => { setQuestion(event.target.value); if (error) setError(""); }}
        onKeyDown={onKeyDown} />
      <div className="aside-actions">
        {asides.length > 0 && <button type="button" className="text-button"
          onClick={() => { api.clearAsides(sessionId).catch(report); }}>{tr("web.aside.clear")}</button>}
        {running
          ? <button type="button" className="icon-button aside-send" aria-label={tr("web.aside.stop")}
            title={tr("web.aside.stop")} onClick={() => { api.stopAside(sessionId).catch(report); }}>
            <Square size={11} weight="fill" /></button>
          : <button className="icon-button aside-send" aria-label={tr("web.aside.send")} title={tr("web.aside.send")}
            disabled={busy || !question.trim()}><ArrowUp size={14} weight="bold" /></button>}
      </div>
    </form>
  </div>;
}

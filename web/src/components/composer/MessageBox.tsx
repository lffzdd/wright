import { isolateHistory } from "@codemirror/commands";
import { EditorView } from "@codemirror/view";
import {
  type FocusEvent, type Ref, useContext, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState,
} from "react";
import { createPortal, flushSync } from "react-dom";
import { WorksContext } from "../../app/useWorks";
import { MentionMark } from "../cards/MentionChip";
import { namedBy } from "../session/mentions";
import { type EditorEvents, messageState } from "./messageEditor";

export type MessageBoxHandle = {
  focus: () => void;
  selection: () => { text: string; from: number; to: number };
  /** Writes there as if it was typed, so it can be undone. The cursor goes after it. */
  replace: (from: number, to: number, text: string) => void;
};

/** When a box went away with the cursor in it. The first message makes a conversation, which has a box of its own. */
let leftAt = 0;
const HANDOVER_MS = 5000;

type Token = { key: number; token: string };

/** The box a message is written in: plain text, in which `@[…]` shows as what it names. */
export function MessageBox({ ref, value, label, placeholder = "", onBlur, ...events }: {
  ref: Ref<MessageBoxHandle>;
  value: string; label: string; placeholder?: string;
  onBlur?: (event: FocusEvent) => void;
} & Pick<EditorEvents, "onChange" | "onKeyDown"> & Partial<Pick<EditorEvents, "onSelect" | "onFiles">>) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView>(null);
  const [tokens, setTokens] = useState<ReadonlyMap<HTMLElement, Token>>(new Map());
  const nextKey = useRef(0);
  const now = useRef({ ...events, label, placeholder });
  now.current = { ...events, label, placeholder };
  const text = value.replace(/\r\n?/g, "\n");

  // The editor is made once; it always asks for the latest.
  const [passed] = useState<EditorEvents>(() => ({
    // At once: an Enter right after a letter sends what is there by then.
    onChange: (...args) => flushSync(() => now.current.onChange(...args)),
    onSelect: (...args) => now.current.onSelect?.(...args),
    onKeyDown: (event) => now.current.onKeyDown(event),
    onFiles: (files) => now.current.onFiles?.(files),
    attributes: () => ({ "aria-label": now.current.label, "aria-placeholder": now.current.placeholder }),
    onToken: (place, token) => setTokens((before) => {
      const after = new Map(before);
      if (token === null) after.delete(place); else after.set(place, { key: nextKey.current++, token });
      return after;
    }),
  }));

  const first = useRef(text);
  useLayoutEffect(() => {
    const editor = new EditorView({ parent: host.current!, state: messageState(first.current, passed) });
    view.current = editor;
    if (Date.now() - leftAt < HANDOVER_MS && document.activeElement === document.body) editor.focus();
    leftAt = 0;
    return () => {
      if (document.activeElement === editor.contentDOM) leftAt = Date.now();
      view.current = null;
      editor.destroy();
    };
  }, [passed]);

  // Sent, taken back or added to from elsewhere.
  useLayoutEffect(() => {
    const editor = view.current;
    if (editor && editor.state.doc.toString() !== text) editor.setState(messageState(text, passed));
  }, [text, passed]);

  useEffect(() => { view.current?.dispatch({}); }, [label, placeholder]);
  // The names are written after the editor has measured the line.
  useEffect(() => { view.current?.requestMeasure(); }, [tokens]);

  useImperativeHandle(ref, () => ({
    focus: () => view.current?.focus(),
    selection: () => {
      const state = view.current?.state;
      if (!state) return { text: first.current, from: first.current.length, to: first.current.length };
      const { from, to } = state.selection.main;
      return { text: state.doc.toString(), from, to };
    },
    replace: (from, to, insert) => view.current?.dispatch({
      changes: { from, to, insert }, selection: { anchor: from + insert.length }, scrollIntoView: true,
      // One step to undo, apart from what is typed around it.
      annotations: isolateHistory.of("full"),
    }),
  }), []);

  const presets = useContext(WorksContext)?.mentions?.works.map(({ name }) => name) ?? [];
  return <div ref={host} className="message-box" onBlur={onBlur}>
    {!text && placeholder && <span className="message-placeholder" aria-hidden="true">{placeholder}</span>}
    {[...tokens].map(([place, { key, token }]) => (
      createPortal(<MentionMark mention={namedBy(token, [], presets)} />, place, key)))}
  </div>;
}

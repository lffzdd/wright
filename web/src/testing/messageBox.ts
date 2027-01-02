import { isolateHistory } from "@codemirror/commands";
import { EditorView } from "@codemirror/view";
import { act } from "@testing-library/react";

const editor = (box: HTMLElement) => {
  const view = EditorView.findFromDOM(box);
  if (!view) throw new Error("This is no message box");
  return view;
};

/** Types into the message box: what stood in it is replaced. */
export function typeMessage(box: HTMLElement, text: string, caret = text.length) {
  act(() => {
    const view = editor(box);
    view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: text }, selection: { anchor: caret },
      annotations: isolateHistory.of("full") });
  });
}

/** What stands in the box, with names as they are sent. */
export const messageText = (box: HTMLElement) => editor(box).state.doc.toString();
export const messageCaret = (box: HTMLElement) => editor(box).state.selection.main.head;
export const placeMessageCaret = (box: HTMLElement, from: number, to = from) => act(() => (
  editor(box).dispatch({ selection: { anchor: from, head: to } })));

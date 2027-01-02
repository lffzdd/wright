import { history, historyKeymap, insertNewline, standardKeymap } from "@codemirror/commands";
import { EditorState, StateField, type Text } from "@codemirror/state";
import { Decoration, type DecorationSet, EditorView, keymap, WidgetType } from "@codemirror/view";

/** What the message box does with what happens in the editor. */
export type EditorEvents = {
  onChange: (text: string, caret: number) => void;
  onSelect: (text: string, caret: number) => void;
  /** Says whether it took the key. Not asked while an input method is at work. */
  onKeyDown: (event: KeyboardEvent) => boolean;
  onFiles: (files: File[]) => void;
  /** What the box is called, for those who do not see it. */
  attributes: () => Record<string, string>;
  /** A place in the text where the name of a token is to be shown, and when it is gone. */
  onToken: (place: HTMLElement, token: string | null) => void;
};

const TOKENS = /@\[([^\]\n]+)\]/g;

/** Stands for `@[…]` in the text: the cursor passes it and a delete takes it as one. */
class TokenWidget extends WidgetType {
  constructor(private readonly token: string, private readonly onToken: EditorEvents["onToken"]) { super(); }
  eq(other: TokenWidget) { return other.token === this.token; }
  toDOM() {
    const place = document.createElement("span");
    place.className = "message-token";
    this.onToken(place, this.token);
    return place;
  }
  destroy(place: HTMLElement) { this.onToken(place, null); }
  // A click puts the cursor beside it.
  ignoreEvent() { return false; }
}

function tokensAsOne(onToken: EditorEvents["onToken"]) {
  const find = (text: Text): DecorationSet => Decoration.set(Array.from(text.toString().matchAll(TOKENS), (found) => {
    const widget = new TokenWidget(found[1].trim(), onToken);
    return Decoration.replace({ widget }).range(found.index, found.index + found[0].length);
  }));
  return StateField.define<DecorationSet>({
    create: (state) => find(state.doc),
    update: (tokens, change) => change.docChanged ? find(change.newDoc) : tokens,
    provide: (field) => [
      EditorView.decorations.from(field), EditorView.atomicRanges.of((view) => view.state.field(field)),
    ],
  });
}

const filesOf = (data: DataTransfer | null): File[] => {
  const direct = Array.from(data?.files ?? []);
  return direct.length ? direct : Array.from(data?.items ?? []).filter((item) => item.kind === "file")
    .map((item) => item.getAsFile()).filter((file): file is File => Boolean(file));
};

/** With nothing selected a text box copies nothing; an editor of code takes the line. */
const nothingSelected = (_event: ClipboardEvent, view: EditorView) => view.state.selection.main.empty;

/** The text as it is when it was put there, not typed: the cursor at its end, and nothing to undo. */
export function messageState(text: string, events: EditorEvents): EditorState {
  return EditorState.create({
    doc: text,
    selection: { anchor: text.length },
    extensions: [
      EditorView.domEventHandlers({
        keydown: (event) => {
          // Enter confirms what an input method offers: it neither sends nor starts a line.
          if (event.isComposing || event.keyCode === 229) return event.key === "Enter";
          return events.onKeyDown(event);
        },
        paste: (event) => {
          const files = filesOf(event.clipboardData);
          if (files.length) events.onFiles(files);
          return files.length > 0;
        },
        // The whole composer takes files that are dropped; the editor would write their text here.
        drop: (event) => filesOf(event.dataTransfer).length > 0,
        copy: nothingSelected,
        cut: nothingSelected,
      }),
      history(),
      keymap.of([{ key: "Enter", run: insertNewline, shift: insertNewline }, ...historyKeymap, ...standardKeymap]),
      EditorView.lineWrapping,
      EditorView.contentAttributes.of(() => ({
        ...events.attributes(), spellcheck: "true", autocorrect: "on", autocapitalize: "sentences",
      })),
      tokensAsOne(events.onToken),
      EditorView.updateListener.of(({ docChanged, selectionSet, state }) => {
        if (!docChanged && !selectionSet) return;
        (docChanged ? events.onChange : events.onSelect)(state.doc.toString(), state.selection.main.head);
      }),
    ],
  });
}

import type { Aside, UiEvent, ViewState } from "./types";

/** Questions asked beside the conversation: the whole list when it changes, and the pieces of an answer. */
export function applyAside(state: ViewState, event: UiEvent): ViewState {
  if (event.type === "aside.updated") return { ...state, asides: event.payload.asides as Aside[] };
  const piece = String(event.payload.piece ?? "");
  return {
    ...state,
    asides: state.asides?.map((item) => item.id === event.payload.id ? { ...item, answer: item.answer + piece } : item),
  };
}

import { act, cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, expect, it, vi } from "vitest";
import { applyEvent } from "../../reducer";
import type { UiEvent, ViewState } from "../../types";
import { Timeline } from "./Timeline";

// Counts how often a reply is drawn, by its text.
const drawn = vi.hoisted(() => new Map<string, number>());
vi.mock("../cards/Messages", async (load) => {
  const original = await load<typeof import("../cards/Messages")>();
  return { ...original, AssistantMessage: (props: Parameters<typeof original.AssistantMessage>[0]) => {
    drawn.set(props.text, (drawn.get(props.text) ?? 0) + 1);
    return <original.AssistantMessage {...props} />;
  } };
});

beforeAll(() => { Element.prototype.scrollTo = () => undefined; });
beforeEach(() => drawn.clear());
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const TURNS = 20;

function emit(state: ViewState, type: string, payload: Record<string, unknown>) {
  const seq = state.last_seq + 1;
  const event: UiEvent = { version: 2, stream_id: "s", seq, event_id: `e${seq}`, emitted_at: "now", project_id: "p",
    session_id: "session", turn_id: "live", type, payload };
  return applyEvent(state, event);
}

/** Twenty finished turns and one that is answering. */
function answering(): ViewState {
  const timeline = Array.from({ length: TURNS }, (_, n) => [
    { id: `msg_${2 * n}`, turn_id: `t${n}`, kind: "text", role: "user", text: `ask ${n}` },
    { id: `msg_${2 * n + 1}`, turn_id: `t${n}`, kind: "text", role: "assistant", text: `reply ${n}` },
  ]).flat() as ViewState["timeline"];
  let state = { stream_id: "s", last_seq: 0, seen: [], connection: "connected",
    session: { session_id: "session", status: "idle", active: true }, history: [], timeline, active_turn: null, plan: {},
    pending_interactions: [], notices: [], queued_commands: [], queue_depth: 0, usage: {} } as unknown as ViewState;
  state = emit(state, "turn.started", { prompt: "next" });
  return emit(state, "content.delta", { piece: "one" });
}

// New callbacks each time, as from a page that renders on every key pressed in the composer.
const page = (state: ViewState) => <Timeline state={state} onViewChanges={() => undefined} onSuggest={() => undefined}
  messageActions={{ regenerate: () => undefined, edit: () => undefined, fork: () => undefined }} />;

const finishedDraws = () => [...drawn].filter(([text]) => text.startsWith("reply ")).reduce((sum, [, count]) => sum + count, 0);

it("does not draw finished turns again while an answer streams, or when the page renders", () => {
  let state = answering();
  const { rerender, container } = render(page(state));
  expect(finishedDraws()).toBeGreaterThanOrEqual(TURNS);
  drawn.clear();
  for (const piece of [" two", " three", " four"]) {
    state = emit(state, "content.delta", { piece });
    rerender(page(state));
  }
  rerender(page(state));
  expect(container.textContent).toContain("one two three four");
  expect(finishedDraws()).toBe(0);
});

it("finds its headings without searching the replies, however many turns there are", async () => {
  // Without a height the headings are not measured.
  vi.spyOn(Element.prototype, "scrollHeight", "get").mockReturnValue(5000);
  const state = answering();
  const { container, rerender } = render(page(state));
  const scroller = container.querySelector(".conversation-scroll") as HTMLElement;
  const one = vi.spyOn(scroller, "querySelector");
  const all = vi.spyOn(scroller, "querySelectorAll");
  rerender(page(emit(state, "content.delta", { piece: " two" })));
  await act(async () => {
    fireEvent.scroll(scroller);
    await new Promise((resolve) => setTimeout(resolve, 50));
  });
  expect(one.mock.calls.length + all.mock.calls.length).toBeLessThan(TURNS / 2);
});

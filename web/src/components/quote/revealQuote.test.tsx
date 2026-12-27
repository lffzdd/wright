import { cleanup, render, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import type { ViewState } from "../../types";
import { Timeline } from "../timeline/Timeline";
import { QuoteTargetContext, type QuoteTarget } from "./quoteContext";
import type { Quote } from "./quotes";

let marked: Range[] = [];
beforeAll(() => {
  Element.prototype.scrollTo = () => undefined;
  Range.prototype.getBoundingClientRect = () => new DOMRect(0, 0, 10, 10);
  Range.prototype.getClientRects = () => [] as unknown as DOMRectList;
  vi.stubGlobal("Highlight", class { constructor(range: Range) { marked.push(range); } });
  vi.stubGlobal("CSS", { ...globalThis.CSS, highlights: new Map() });
});
afterEach(() => { cleanup(); marked = []; });

const LONG = Array.from({ length: 40 }, (_, n) => `line ${n}`).join("\n");
const tool = (n: number) => ({ id: `c${n}`, call_id: `c${n}`, turn_id: "t", kind: "tool", name: "shell", phase: "succeeded",
  arguments: { command: "ls" }, output: `output of ${n}`, data: { exit_code: 0, stdout: `output of ${n}` } });
const state = { stream_id: "s", last_seq: 0, seen: [], connection: "connected", history: [], active_turn: null, plan: {},
  session: { session_id: "session", status: "idle", active: true }, pending_interactions: [], notices: [],
  queued_commands: [], queue_depth: 0, usage: {}, timeline: [
    { id: "msg_0", turn_id: "t", kind: "text", role: "user", text: LONG },
    { id: "msg_1", turn_id: "t", kind: "text", role: "assistant", text: "First I look at the total." },
    tool(1), tool(2), tool(3), tool(4), tool(5),
    { id: "msg_9", turn_id: "t", kind: "text", role: "assistant", text: "The total is fine." },
  ] } as unknown as ViewState;

function follow(quote: Omit<Quote, "from">) {
  const target: QuoteTarget = { quote: { from: "main", ...quote }, request: Date.now(), onMissing: vi.fn() };
  const view = render(<Timeline state={state} quoteScope="main" />);
  const show = (scope: "main" | "side") => view.rerender(<QuoteTargetContext.Provider value={target}>
    <Timeline state={state} quoteScope={scope} /></QuoteTargetContext.Provider>);
  return { target, show, ...view };
}

it.each([
  ["a remark in folded work", { text: "the total", at: "msg_1:text", nth: 1 }, "msg_1:text"],
  ["what a folded tool printed", { text: "output of 4", at: "c4", nth: 1 }, "c4"],
  ["the folded middle of a long message", { text: "line 20", at: "msg_0", nth: 1 }, "msg_0"],
  ["the answer, for a quote without a place", { text: "total is" }, "msg_9:text"],
])("opens and marks %s", async (_what, quote, row) => {
  const { show } = follow(quote);
  show("main");
  await waitFor(() => expect(marked).toHaveLength(1));
  const element = marked[0].startContainer.parentElement!;
  expect(marked[0].toString().toLowerCase()).toBe(quote.text);
  expect(element.closest("[hidden]")).toBeNull();
  const { contextId, callId, tocId } = element.closest<HTMLElement>("[data-context-id], [data-call-id], [data-toc-id]")!.dataset;
  expect(contextId ?? callId ?? tocId).toBe(row);
});

it("says when the text is gone, and leaves the other conversation alone", async () => {
  const gone = follow({ text: "never said", at: "msg_77:text", nth: 1 });
  gone.show("side");
  await new Promise((done) => { setTimeout(done, 50); });
  expect(gone.target.onMissing).not.toHaveBeenCalled();
  cleanup();
  const missed = follow({ text: "never said", at: "msg_77:text", nth: 1 });
  missed.show("main");
  await waitFor(() => expect(missed.target.onMissing).toHaveBeenCalledTimes(1), { timeout: 3000 });
  expect(marked).toHaveLength(0);
});

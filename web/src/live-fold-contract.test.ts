import { expect, it } from "vitest";
import contract from "./live-fold-contract.json";
import { applyEvent } from "./reducer";
import type { UiEvent, ViewState } from "./types";

const start: ViewState = {
  stream_id: "stream", last_seq: 0, seen: [], connection: "connected", timeline: [],
  session: { session_id: "session", status: "idle", active: true },
  history: [], active_turn: null, plan: {}, pending_interactions: [], notices: [],
  queued_commands: [], queue_depth: 0,
  usage: { prompt_tokens: null, completion_tokens: null, total_tokens: null,
    request_prompt_tokens: null, request_completion_tokens: null, request_total_tokens: null,
    context_tokens: null, context_limit: null },
};

// The server folds the same events for a page that loads mid-turn (tests/test_web_stream_recovery.py).
it("shows a running turn the way a reload does", () => {
  const view = contract.events.reduce((state, item, index) => applyEvent(state, {
    version: 2, stream_id: "stream", seq: index + 1, event_id: `event-${index + 1}`, emitted_at: item.at,
    project_id: "project", session_id: "session", turn_id: "turn-1", type: item.type, payload: item.payload,
  } as UiEvent), start);
  const { expected } = contract;
  expect(view.timeline?.map((item) => item.id)).toEqual(expected.timeline.map((item) => item.id));
  expect(view.timeline).toMatchObject(expected.timeline);
  expect(view.active_turn?.started_at).toBe(expected.started_at);
  expect(view.active_turn?.tools).toMatchObject(expected.tools);
  expect(view.agents).toMatchObject([expected.agent]);
  expect(view.agents?.[0].tools).toMatchObject(expected.agent_tools);
  expect(view.notices.map((notice) => notice.text)).toEqual(expected.notices);
  expect(view.asides).toEqual(expected.asides);
});

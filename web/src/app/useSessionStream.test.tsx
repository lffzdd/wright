import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useSessionStream } from "./useSessionStream";

class FakeSocket {
  static OPEN = 1;
  static all: FakeSocket[] = [];
  readyState = 0;
  onopen?: () => void;
  onclose?: () => void;
  constructor() { FakeSocket.all.push(this); }
  open() { this.readyState = 1; this.onopen?.(); }
  close() { this.readyState = 3; }
  drop() { this.readyState = 3; this.onclose?.(); }
}

const snapshot = {
  stream_id: "stream", last_seq: 0, session: { session_id: "s1", active: true, status: "idle" }, history: [], timeline: [],
  active_turn: null, plan: {}, pending_interactions: [], usage: {},
};
let status = 200;

beforeEach(() => {
  vi.useFakeTimers();
  status = 200;
  FakeSocket.all = [];
  vi.stubGlobal("WebSocket", FakeSocket);
  vi.stubGlobal("fetch", vi.fn(async () => new Response(
    JSON.stringify(status === 200 ? snapshot : { detail: "authentication required" }), { status })));
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });

const advance = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const latest = () => FakeSocket.all[FakeSocket.all.length - 1];

async function openStream() {
  const setFatal = vi.fn();
  const props = {
    selected: "s1", browsing: "live" as const, setBrowsing: vi.fn(), sessions: [], workspaceId: { current: null },
    refreshSessions: vi.fn(async () => []), draftsRef: { current: {} }, updateDraft: vi.fn(), setFatal,
  };
  const { result } = renderHook(() => useSessionStream(props));
  await advance(10);
  await act(async () => latest().open());
  return { result, setFatal };
}

it("reconnects quickly after every drop of a stream that had been working", async () => {
  await openStream();
  for (let drop = 1; drop <= 6; drop += 1) {
    await advance(60_000);
    await act(async () => latest().drop());
    await advance(600);
    expect(FakeSocket.all).toHaveLength(drop + 1);
    await act(async () => latest().open());
  }
});

it("waits longer each time while the stream keeps failing", async () => {
  await openStream();
  await act(async () => latest().drop());
  await advance(600);
  await act(async () => latest().drop());
  await advance(600);
  expect(FakeSocket.all).toHaveLength(2);
  await advance(500);
  expect(FakeSocket.all).toHaveLength(3);
});

it("says once how to sign in again when a restarted server no longer knows this page", async () => {
  const { result, setFatal } = await openStream();
  status = 401;
  await act(async () => latest().drop());
  await advance(600);
  await act(async () => latest().drop());
  await advance(1_100);
  expect(setFatal).toHaveBeenCalledTimes(1);
  expect(setFatal.mock.calls[0][0]).toContain("Wright was restarted");
  expect(result.current.state?.connection).toBe("reconnecting");
  status = 200;
  await act(async () => latest().drop());
  await advance(2_100);
  await act(async () => latest().open());
  expect(setFatal).toHaveBeenLastCalledWith("");
  expect(result.current.state?.connection).toBe("connected");
});

it("refreshes the panels without fetching the conversation again", async () => {
  await openStream();
  await advance(500);
  const urls = vi.mocked(fetch).mock.calls.map(([input]) => String(input)).filter((url) => url.includes("/snapshot"));
  expect(urls.length).toBeGreaterThan(1);
  expect(urls.slice(1).every((url) => url.endsWith("?transcript=false"))).toBe(true);
});

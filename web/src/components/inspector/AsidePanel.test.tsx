import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Aside } from "../../types";
import { AsidePanel } from "./AsidePanel";

const item = (changes: Partial<Aside>): Aside =>
  ({ id: "q1", question: "Why?", answer: "", status: "running", ...changes });
const requests: Array<{ path: string; method: string; body: unknown }> = [];
let reply: () => Response;

beforeEach(() => {
  requests.length = 0;
  reply = () => new Response("{}", { headers: { "content-type": "application/json" } });
  vi.stubGlobal("fetch", vi.fn(async (path: string, init?: RequestInit) => {
    requests.push({ path, method: init?.method ?? "GET", body: init?.body ? JSON.parse(String(init.body)) : null });
    return reply();
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const box = () => screen.getByRole("textbox") as HTMLTextAreaElement;

it("asks on Enter, and starts a new line on Shift+Enter", async () => {
  render(<AsidePanel sessionId="s" asides={[]} />);
  expect(document.activeElement).toBe(box());
  fireEvent.change(box(), { target: { value: " Why this file? " } });
  fireEvent.keyDown(box(), { key: "Enter", shiftKey: true });
  expect(requests).toEqual([]);
  fireEvent.keyDown(box(), { key: "Enter" });
  expect(requests).toEqual([
    { path: "/api/v1/sessions/s/asides", method: "POST", body: { question: "Why this file?" } },
  ]);
  expect(box().value).toBe("");
});

it("gives the question back when it could not be asked", async () => {
  reply = () => new Response(JSON.stringify({ detail: "session is closed" }), { status: 409 });
  render(<AsidePanel sessionId="s" asides={[]} />);
  fireEvent.change(box(), { target: { value: "Why?" } });
  fireEvent.keyDown(box(), { key: "Enter" });
  expect((await screen.findByRole("alert")).textContent).toContain("session is closed");
  await waitFor(() => expect(box().value).toBe("Why?"));
});

it("offers Stop while an answer is written, and keeps the next question in the box", () => {
  render(<AsidePanel sessionId="s" asides={[item({})]} />);
  expect(screen.getByRole("status").textContent).toBe("Answering…");
  fireEvent.change(box(), { target: { value: "And then?" } });
  fireEvent.keyDown(box(), { key: "Enter" });
  expect(requests).toEqual([]);
  expect(box().value).toBe("And then?");
  fireEvent.click(screen.getByRole("button", { name: "Stop answering" }));
  expect(requests[0].path).toBe("/api/v1/sessions/s/asides/stop");
});

it("shows answers as text, a failure with its reason, and clears the list", () => {
  render(<AsidePanel sessionId="s" asides={[
    item({ status: "done", answer: "Because of **rounding**." }),
    item({ id: "q2", status: "failed", error_code: "error.aside_failed", error_params: { detail: "HTTP 500" } }),
  ]} />);
  expect(screen.getByText("rounding").tagName).toBe("STRONG");
  expect(screen.getByRole("alert").textContent).toBe("No answer came back: HTTP 500");
  fireEvent.click(screen.getByRole("button", { name: "Clear" }));
  expect(requests[0]).toMatchObject({ path: "/api/v1/sessions/s/asides", method: "DELETE" });
});

it("respects takesFocus, re-focuses on shortcut request, honors sendWithModifier and stops Escape bubbling", () => {
  const parentKey = vi.fn();
  const { rerender } = render(<div onKeyDown={parentKey}>
    <AsidePanel sessionId="s" asides={[]} takesFocus={false} focusRequest={0} sendWithModifier />
  </div>);
  expect(document.activeElement).not.toBe(box());

  rerender(<div onKeyDown={parentKey}>
    <AsidePanel sessionId="s" asides={[]} takesFocus focusRequest={1} sendWithModifier />
  </div>);
  expect(document.activeElement).toBe(box());

  fireEvent.change(box(), { target: { value: "Check mod send" } });
  fireEvent.keyDown(box(), { key: "Enter" });
  expect(requests).toEqual([]);
  parentKey.mockClear();
  fireEvent.keyDown(box(), { key: "Escape" });
  expect(parentKey).not.toHaveBeenCalled();

  fireEvent.keyDown(box(), { key: "Enter", metaKey: true });
  expect(requests).toHaveLength(1);
});

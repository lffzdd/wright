import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import { setLocale } from "../../i18n";
import type { RecordedRequest } from "../../types";
import { RequestHistoryDialog } from "./RequestHistoryDialog";

const recorded = (id: string, reply: string): RecordedRequest => ({
  items: [{ id: `${id}:prompt`, label: "User", tokens: 5, category: "user", seq: 0, content: "hello" }],
  tokens: 5, used: 5, calibrated_used: 120, limit: 1000, turns: [],
  meta: { id, model: "glm" }, response: { content: reply, duration_ms: 1500 },
});

beforeEach(() => setLocale("en"));
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("opens on the turn's last call and steps back to earlier ones", async () => {
  vi.spyOn(api, "turnRequests").mockResolvedValue({ requests: ["req_a", "req_b"] });
  const read = vi.spyOn(api, "recordedRequest").mockImplementation(async (_session, id) =>
    recorded(id, id === "req_a" ? "first reply" : "second reply"));
  render(<RequestHistoryDialog sessionId="s1" turn={3} onClose={() => undefined} />);

  expect(await screen.findByText("second reply")).toBeTruthy();
  expect(screen.getByText("Call 2 of 2")).toBeTruthy();
  expect(screen.getByText("glm · 1.5s")).toBeTruthy();
  expect(api.turnRequests).toHaveBeenCalledWith("s1", 3);

  fireEvent.click(screen.getByRole("button", { name: "Previous call" }));
  expect(await screen.findByText("first reply")).toBeTruthy();
  expect(screen.getByText("Call 1 of 2")).toBeTruthy();
  expect(read).toHaveBeenLastCalledWith("s1", "req_a");
  expect((screen.getByRole("button", { name: "Previous call" }) as HTMLButtonElement).disabled).toBe(true);
});

it("says so when the turn kept no requests", async () => {
  vi.spyOn(api, "turnRequests").mockResolvedValue({ requests: [] });
  const read = vi.spyOn(api, "recordedRequest");
  render(<RequestHistoryDialog sessionId="s1" turn={0} onClose={() => undefined} />);
  expect(await screen.findByText(/No model requests were kept/)).toBeTruthy();
  expect(read).not.toHaveBeenCalled();
});

it("shows what each call used: input and its cache share, output and its reasoning, cost", async () => {
  vi.spyOn(api, "turnRequests").mockResolvedValue({ requests: ["req_a"] });
  vi.spyOn(api, "recordedRequest").mockResolvedValue({
    ...recorded("req_a", "reply"),
    response: { content: "reply", duration_ms: 900, usage: {
      prompt_tokens: 40_000, completion_tokens: 1_200, cache_read_tokens: 36_000, reasoning_tokens: 300,
      cost_usd: 0.0123, unpriced_requests: 0,
    } },
  });
  render(<RequestHistoryDialog sessionId="s1" turn={0} onClose={() => undefined} />);
  expect(await screen.findByText("In 40K")).toBeTruthy();
  // One call alone is never flagged: the first call has nothing cached yet.
  expect(screen.getByText("90% cached").hasAttribute("data-low")).toBe(false);
  expect(screen.getByText("Out 1.2K")).toBeTruthy();
  expect(screen.getByText("300 reasoning")).toBeTruthy();
  expect(screen.getByText("$0.0123")).toBeTruthy();
});

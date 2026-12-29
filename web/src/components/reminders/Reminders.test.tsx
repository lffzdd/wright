import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Reminder } from "../../types";
import { againChoices } from "./again";
import { Reminders } from "./Reminders";

const NOW = new Date(2026, 11, 29, 15, 0).getTime();
const reminder = (over: Partial<Reminder> = {}): Reminder => ({
  run_id: "r1", schedule_id: "j1", project_id: "p", project: "shop", session_id: "s1", text: "Push the code",
  due_at: NOW / 1000, told_at: NOW / 1000, ...over,
});
let rows: Reminder[];
let sent: Array<{ url: string; body: unknown }>;

beforeEach(() => {
  vi.useFakeTimers({ now: NOW });
  localStorage.setItem("wright.locale", "en");
  rows = [];
  sent = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") sent.push({ url, body: JSON.parse(String(init.body)) });
    return { ok: true, statusText: "OK", json: async () => (init?.method === "POST" ? { answered: true } : rows) };
  }));
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });

const show = async (openSession = vi.fn(async () => undefined)) => {
  render(<Reminders ready notify project="p" sessions={[{ session_id: "s1" }]} openSession={openSession} onError={() => undefined} />);
  await act(() => vi.advanceTimersByTimeAsync(0));
  return openSession;
};

it("stays until it is answered, and does not come back with a list from before", async () => {
  rows = [reminder()];
  await show();
  expect(screen.getByText("Push the code")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Got it" }));
  await act(() => vi.advanceTimersByTimeAsync(5_000));
  expect(screen.queryByText("Push the code")).toBeNull();
  expect(sent).toEqual([{ url: "/api/v1/reminders/p/r1", body: { told_at: NOW / 1000 } }]);
  // Told again at another time, it is a new one.
  rows = [reminder({ told_at: NOW / 1000 + 600 })];
  await act(() => vi.advanceTimersByTimeAsync(5_000));
  expect(screen.getByText("Push the code")).toBeTruthy();
});

it("can come again later, and says when it was meant for and in which project", async () => {
  rows = [reminder({ due_at: NOW / 1000 - 7200, told_at: NOW / 1000 - 7200, project_id: "other", session_id: "gone" })];
  await show();
  expect(screen.getByText(/^Was due: Today .* · shop$/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Open its conversation" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Later" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "In 10 minutes" }));
  expect(sent).toEqual([{ url: "/api/v1/reminders/other/r1", body: { told_at: NOW / 1000 - 7200, again_at: NOW / 1000 + 600 } }]);
});

it("opens the conversation it comes from", async () => {
  rows = [reminder()];
  const openSession = await show();
  fireEvent.click(screen.getByRole("button", { name: "Open its conversation" }));
  expect(openSession).toHaveBeenCalledWith("s1");
  expect(sent).toHaveLength(1);
});

it("sends one system notification for each that comes while the page is open", async () => {
  const notices: string[] = [];
  vi.stubGlobal("Notification", class { static permission = "granted"; constructor(title: string) { notices.push(title); } });
  rows = [reminder({ text: "Was there" })];
  await show();
  rows = [...rows, reminder({ run_id: "r2", text: "Just now" })];
  await act(() => vi.advanceTimersByTimeAsync(15_000));
  expect(notices).toEqual(["Just now"]);
});

it("offers tomorrow at nine", () => {
  expect(againChoices(new Date(2026, 11, 31, 23, 0)).at(-1)?.at).toBe(new Date(2027, 0, 1, 9).getTime() / 1000);
});

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { RequestedTab } from "../../app/useFocusRequests";
import type { SideSummary, ViewState } from "../../types";
import { emptyDraft } from "../composer/draft";
import { Inspector } from "../inspector/Inspector";
import { SentQuotes } from "../quote/SentQuotes";
import { DialogHost } from "../ui/dialogs";
import { SideChatScope } from "./SideChatScope";

vi.mock("./SidePanel", () => ({
  SidePanel: ({ sideId, active }: { sideId: string; active: boolean }) => (
    <div data-testid={sideId} hidden={!active} />),
}));

const state = {
  session: { session_id: "s", active: true, status: "idle", execution_root: "/p" }, plan: {}, pending_interactions: [],
  usage: {}, connection: "connected", timeline: [],
} as unknown as ViewState;
const side = (n: number, more: Partial<SideSummary> = {}): SideSummary => ({
  session_id: `s-side-0000000${n}`, title: `Question ${n}`, talked_at: "2026-12-27T10:00:00+00:00", execution: "idle",
  pending_interactions: 0, ...more,
});
const drafts = { draftFor: () => emptyDraft(), draftsRef: { current: {} }, updateDraft: vi.fn() };
const onMissing = vi.fn();
const showSide = vi.fn();
const console_ = (tab?: RequestedTab, request = 1, extra?: ReactNode) => <SideChatScope mainId="s" live drafts={drafts}
  toMain={vi.fn()} showSide={showSide} showMain={vi.fn()} onFilesChanged={vi.fn()} onMissing={onMissing}
  onError={vi.fn()} settings={{ projectId: "p", models: [], sendWithModifier: false, onManageModels: vi.fn(),
    onViewChanges: vi.fn() }}>
  <Inspector state={state} sessionId="s" open close={() => undefined} tabRequest={tab && { tab, request }} />
  {extra}<DialogHost /></SideChatScope>;
const tabNames = () => [...document.querySelectorAll(".panel-tab-label")].map((item) => item.textContent);
const shown = () => [...document.querySelectorAll<HTMLElement>("[data-testid^='s-side']")]
  .filter((item) => !item.hidden).map((item) => item.dataset.testid);
const have = (...sides: SideSummary[]) => vi.spyOn(api, "sides").mockResolvedValue({ sides });

beforeEach(() => {
  vi.spyOn(api, "changes").mockResolvedValue({ changes: [], baseline: "HEAD", local_warning: false });
  vi.spyOn(api, "leaveSide").mockResolvedValue({ left: true });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.clearAllMocks(); localStorage.clear(); });

it("opens another one from the menu each time, and the shortcut goes back to the last", async () => {
  have();
  const view = render(console_());
  const another = () => {
    fireEvent.click(screen.getByRole("button", { name: "Open in a tab" }));
    fireEvent.click(screen.getByRole("menuitem", { name: /Side chat/ }));
  };
  another();
  const [first] = shown();
  another();
  const [second] = shown();
  expect(second).not.toBe(first);
  expect(tabNames()).toEqual(["Overview", "Side chat", "Side chat"]);
  fireEvent.click(screen.getByRole("tab", { name: "Overview" }));
  view.rerender(console_("aside"));
  await waitFor(() => expect(shown()).toEqual([second]));
});

it("keeps a closed one in the overview, where it opens again or is deleted", async () => {
  have(side(1), side(2, { execution: "running" }));
  const remove = vi.spyOn(api, "deleteSide").mockResolvedValue({ deleted: true });
  render(console_());
  fireEvent.click(await screen.findByRole("button", { name: /^Question 1/ }));
  expect(tabNames()).toEqual(["Overview", "Question 1"]);
  fireEvent.click(screen.getByRole("button", { name: "Close Question 1" }));
  expect(tabNames()).toEqual(["Overview"]);
  expect(api.leaveSide).toHaveBeenCalledWith("s", "s-side-00000001");

  fireEvent.click(await screen.findByRole("button", { name: "Delete: Question 1" }));
  expect(remove).not.toHaveBeenCalled();
  have(side(2));
  fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
  await waitFor(() => expect(remove).toHaveBeenCalledWith("s", "s-side-00000001"));
  await waitFor(() => expect(screen.queryByRole("button", { name: /^Question 1/ })).toBeNull());
  expect(screen.getByRole("button", { name: /^Question 2/ })).toBeTruthy();
});

it("follows a quote to the one it stands in, unless that was deleted", async () => {
  have(side(1), side(2));
  const quote = (n: number) => ({ from: "side" as const, text: `words ${n}`, side: `s-side-0000000${n}` });
  render(console_(undefined, 1, <SentQuotes quotes={[quote(1), quote(7)]} />));
  await screen.findByRole("button", { name: /^Question 1/ });
  fireEvent.click(screen.getByText("words 1"));
  expect(showSide).toHaveBeenLastCalledWith("s-side-00000001");
  fireEvent.click(screen.getByText("words 7"));
  expect(showSide).toHaveBeenCalledTimes(1);
  expect(onMissing).toHaveBeenCalledTimes(1);
});

it("follows a quote from the time when there was only one to that one", async () => {
  have(side(1), side(2, { session_id: "s-side", title: "The only one" }));
  render(console_(undefined, 1, <SentQuotes quotes={[{ from: "side", text: "old words" }]} />));
  fireEvent.click(await screen.findByRole("button", { name: /^Question 1/ }));
  fireEvent.click(screen.getByText("old words"));
  expect(showSide).toHaveBeenLastCalledWith("s-side");
  expect(onMissing).not.toHaveBeenCalled();
});

it("finds the tab of the time when there was only one", () => {
  have();
  localStorage.setItem("wright.inspector.tabs", JSON.stringify({
    s: { open: ["files", "aside"], active: "aside", lower: null, recent: ["files"] },
  }));
  render(console_());
  expect(shown()).toEqual(["s-side"]);
});

import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import { setLocale } from "../../i18n";
import type { GitChange, TimelineItem, ViewState } from "../../types";
import { ChangesPanel } from "../inspector/ChangesPanel";
import { Timeline } from "../timeline/Timeline";
import { fixRequest, latestReview, placeFindings, type Finding } from "./findings";
import { forgetReviews, showFinding } from "./reviewStore";

const finding = (id: string, more: Partial<Finding> = {}): Finding => ({
  id, path: "src/a.txt", line: 2, code: "new", severity: "medium", title: `Problem ${id}`, body: `Why ${id}.`, ...more,
});
const reviewItem = (callId: string, findings: Finding[]) => ({
  id: `item-${callId}`, kind: "tool", name: "report_findings", call_id: callId, turn_id: "t1", phase: "completed",
  result: { ok: true, data: { note: "" }, display: { findings } },
}) as unknown as TimelineItem;
const state = (...timeline: TimelineItem[]) => ({
  stream_id: "s", last_seq: 0, seen: [], connection: "connected",
  session: { session_id: "a", status: "idle", active: true, execution_root: "/project" },
  history: [], timeline, active_turn: null, plan: {}, pending_interactions: [], notices: [], queued_commands: [],
  queue_depth: 0, usage: {},
}) as unknown as ViewState;
const PATCH = "--- a/src/a.txt\n+++ b/src/a.txt\n@@ -1,2 +1,3 @@\n first\n-old\n+new\n+last\n";
const row = (path: string) => ({ path, status: "M", unstaged: true, additions: 2, deletions: 1, patch: PATCH,
  capabilities: { stage: true, unstage: false, discard: true, hunk: true } }) as GitChange;
const lists = (uncommitted: string[], branch: string[] = []) => vi.spyOn(api, "changes").mockImplementation(
  async (_id, scope) => ({ git: true, revision: "r", baseline: "main", local_warning: false, scope,
    changes: ({ branch, unstaged: uncommitted } as Record<string, string[]>)[scope ?? ""]?.map(row) ?? [] }));

beforeEach(() => { setLocale("en"); localStorage.clear(); forgetReviews(); lists(["src/a.txt"]); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("puts a finding under its line, also after the line has moved", () => {
  const { at, above, changed } = placeFindings([
    finding("1"), finding("2", { line: 40, code: "last" }), finding("3", { line: 2, code: "gone" }),
    finding("4", { line: null, code: "" }), finding("5", { line: 90, code: "elsewhere" }),
  ], PATCH);
  expect([...at].map(([index, items]) => [index, items.map((item) => item.id)])).toEqual([[5, ["1"]], [6, ["2"]]]);
  expect(above.map((item) => item.id)).toEqual(["3", "4", "5"]);
  expect([...changed]).toEqual(["3"]);
});

it("takes the last review, and an empty one counts", () => {
  expect(latestReview(state())).toBeNull();
  expect(latestReview(state(reviewItem("r1", [finding("1")]), reviewItem("r2", [])))?.findings).toEqual([]);
});

it("asks for a fix with the place, the code and the reason", () => {
  expect(fixRequest([finding("1")], "Fix this.")).toBe("Fix this.\n\nsrc/a.txt:2\n> new\nProblem 1\nWhy 1.");
  expect(fixRequest([finding("1"), finding("2", { line: null, code: "" })], "Fix these."))
    .toContain("\n\n2. src/a.txt\nProblem 2\nWhy 2.");
});

it("shows a review in the conversation, not folded into the steps, and hands over what is open", () => {
  const ask = vi.fn(), view = vi.fn();
  render(<Timeline state={state(reviewItem("r1", [finding("1"), finding("2")]))} onAsk={ask} onViewChanges={view} />);
  const card = screen.getByRole("region", { name: "Code review" });
  expect(within(card).getByText("2 findings")).toBeTruthy();
  fireEvent.click(within(card).getAllByRole("button", { name: "src/a.txt:2" })[1]);
  expect(view).toHaveBeenCalledOnce();
  fireEvent.click(within(card).getByRole("button", { name: "Fix all" }));
  expect(ask.mock.calls[0][0]).toContain("2. src/a.txt:2");
  expect(within(card).getAllByText("Handed over")).toHaveLength(2);
  expect(within(card).queryByRole("button", { name: "Fix all" })).toBeNull();
});

it("says that a review found nothing", () => {
  render(<Timeline state={state(reviewItem("r1", []))} />);
  expect(screen.getByText("Nothing found")).toBeTruthy();
});

it("goes through the findings at their lines, one by one", async () => {
  const ask = vi.fn();
  const review = state(reviewItem("r1", [finding("1"), finding("2", { line: 3, code: "last" })]));
  render(<ChangesPanel sessionId="a" state={review} onFeedback={ask} />);
  const first = await screen.findByRole("article", { name: "Problem 1" });
  expect(first.closest("tr")?.previousElementSibling?.textContent).toContain("new");
  fireEvent.click(screen.getByRole("button", { name: "Next finding" }));
  expect(screen.getByText("1/2")).toBeTruthy();
  fireEvent.click(within(first).getByRole("button", { name: "Fix" }));
  expect(ask.mock.calls[0][0]).toContain("Problem 1");
  // The next one is up, and the handed over one is gone.
  await waitFor(() => expect(screen.getByRole("article").classList.contains("current")).toBe(true));
  expect(screen.getByRole("article").getAttribute("aria-label")).toBe("Problem 2");
  fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  expect(screen.queryByRole("region", { name: "Code review" })).toBeNull();
});

it("remembers what was dismissed after the page is loaded again", async () => {
  const review = state(reviewItem("r1", [finding("1")]));
  const { unmount } = render(<ChangesPanel sessionId="a" state={review} />);
  fireEvent.click(within(await screen.findByRole("article")).getByRole("button", { name: "Dismiss" }));
  unmount(); forgetReviews();
  render(<ChangesPanel sessionId="a" state={review} />);
  await screen.findByRole("button", { name: /M\s*src\/a.txt/ });
  expect(screen.queryByRole("article")).toBeNull();
});

it("looks for a committed file in the changes of the branch", async () => {
  lists([], ["src/a.txt"]);
  const found = [finding("1")];
  showFinding("a", { callId: "r1", findings: found }, "1", "r1");
  render(<ChangesPanel sessionId="a" state={state(reviewItem("r1", found))} />);
  const note = await screen.findByRole("article", { name: "Problem 1" });
  expect(note.closest("tr.diff-note")).toBeTruthy();
});

it("shows a finding above the files when its file is in no list", async () => {
  const found = [finding("1", { path: "other.txt" })];
  showFinding("a", { callId: "r1", findings: found }, "1", "r1");
  const open = vi.fn();
  render(<ChangesPanel sessionId="a" state={state(reviewItem("r1", found))} onOpenFile={open} />);
  const note = await screen.findByRole("article", { name: "Problem 1" });
  fireEvent.click(within(note).getByRole("button", { name: "other.txt:2" }));
  expect(open).toHaveBeenCalledWith("other.txt", 2);
});

it("lets a newer review take over from the one that was looked at", async () => {
  showFinding("a", { callId: "r1", findings: [finding("1")] }, "1", "r1");
  render(<ChangesPanel sessionId="a"
    state={state(reviewItem("r1", [finding("1")]), reviewItem("r2", [finding("9")]))} />);
  expect((await screen.findByRole("article")).getAttribute("aria-label")).toBe("Problem 9");
});

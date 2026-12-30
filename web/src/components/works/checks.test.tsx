import { act, cleanup, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import { t } from "../../i18n";
import type { CheckAnswer, ViewState, Work, WorkCheck, WorkChecks } from "../../types";
import { ChecksView } from "./ChecksView";
import { answerChanges, isStale } from "./checkChanges";
import { useWorkChecks, type WorkChecksState } from "./useWorkChecks";

const work = { id: "letters", name: "Letters" } as Work;
const made: CheckAnswer["made"] = {
  instructions: "Be kind.", blocks: ["knowledge", "memory"], works: [], knowledge: [], servers: [], skills: [], model: "", effort: "",
};
const answer = (values: Partial<CheckAnswer> = {}): CheckAnswer => ({
  text: "We send a new one.", made, model: "luna", tokens: 2400, seconds: 3, refused: [], project: "tea", ...values,
});
const lighter = answer({ text: "So sorry!", tokens: 1700, made: { ...made, instructions: "Be warm.", blocks: ["knowledge"] } });
const check = (values: Partial<WorkCheck> = {}): WorkCheck => ({
  id: "c1", prompt: "Broken pot?", base: answer(), latest: null, error: "", state: "", ...values,
});
const viewOf = (...checks: WorkCheck[]): WorkChecks => ({ checks, made, project: "tea" });

beforeEach(() => vi.useFakeTimers());
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.useRealTimers(); });

function show(view: WorkChecks, values: Partial<WorkChecksState> = {}) {
  const checks = {
    view, error: "", running: false, keep: vi.fn(), run: vi.fn(), stop: vi.fn(), accept: vi.fn(), remove: vi.fn(), ...values,
  };
  render(<ChecksView checks={checks} view={view} work={work} />);
  return checks;
}

it("names what changed between two answers", () => {
  expect(answerChanges(answer(), lighter, t)).toEqual(["Instructions changed", "－ Memory"]);
  expect(answerChanges(answer(), answer({ model: "terra" }), t)).toEqual(["Model: terra"]);
  expect(isStale(answer(), made)).toBe(false);
  expect(isStale(lighter, made)).toBe(true);
});

it("puts both answers side by side and lets the person take the new one", () => {
  const checks = show(viewOf(check({ latest: lighter })));
  expect(screen.getByRole("region", { name: "Before" }).textContent).toContain("We send a new one.");
  expect(screen.getByRole("region", { name: "Now" }).textContent).toContain("1.7k");
  fireEvent.click(screen.getByRole("button", { name: "Take the new one" }));
  expect(checks.accept).toHaveBeenCalledWith("c1");
});

it("says a change once when it is the same for all", () => {
  show(viewOf(check({ latest: lighter }), check({ id: "c2", latest: lighter })));
  expect(screen.getAllByText("Instructions changed")).toHaveLength(1);
  cleanup();
  show(viewOf(check({ latest: lighter }), check({ id: "c2", latest: answer({ model: "terra" }) })));
  expect(screen.getByText("Model: terra").closest("li")).not.toBeNull();
});

it("says what asking again takes, and that a change is not asked yet", () => {
  const checks = show(viewOf(check({ base: lighter }), check({ id: "c2", base: lighter })));
  expect(screen.getByText("Changed since they were asked")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Ask again · about 3.4k" }));
  expect(checks.run).toHaveBeenCalledWith();
});

it("tells what was not done, and why a question has no answer", () => {
  const refused = [{ tool: "write", subject: "docs/a.md" }];
  show(viewOf(check({ base: answer({ refused, tokens: null }) }), check({ id: "c2", base: null, error: "no key" })));
  expect(screen.getByText("Not done here: docs/a.md")).toBeDefined();
  expect(screen.getByText("Could not be asked: no key")).toBeDefined();
  // One was never counted, so there is no number to give.
  expect(screen.getByRole("button", { name: "Ask again" })).toBeDefined();
});

it("shows what an answer did to the files, and why it could only read", () => {
  const patch = "--- a/shop.py\n+++ b/shop.py\n@@ -1 +1 @@\n-old line\n+new line\n";
  const changes = [
    { path: "shop.py", additions: 1, deletions: 1, patch }, { path: "logo.png", additions: 0, deletions: 0, patch: "" },
  ];
  show(viewOf(check({ base: answer({ changes }) }), check({ id: "c2", base: answer({ read_only: "hooks" }) })));
  const files = screen.getByRole("list", { name: "Changed files" });
  expect(files.textContent).toContain("shop.py+1−1");
  fireEvent.click(screen.getByRole("button", { name: /shop.py/ }));
  expect(screen.getByRole("region", { name: "shop.py" }).textContent).toContain("new line");
  expect(screen.getByRole("region", { name: "logo.png" }).textContent).toContain("Too long to keep, or not text");
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByText("Only read: you have hooks, which run outside the sandbox")).toBeDefined();
});

it("follows the questions while they are answered, and no longer", async () => {
  const load = vi.spyOn(api, "workChecks").mockResolvedValue(viewOf(check()));
  vi.spyOn(api, "runChecks").mockResolvedValue(viewOf(check({ state: "running" })));
  const { result } = renderHook(() => useWorkChecks(work, "p"));
  await act(() => vi.advanceTimersByTimeAsync(500));
  expect(load).toHaveBeenCalledTimes(1);
  await act(async () => { result.current.run(); await vi.advanceTimersByTimeAsync(0); });
  expect(result.current.running).toBe(true);
  await act(() => vi.advanceTimersByTimeAsync(1300));
  expect(result.current.running).toBe(false);
  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(load).toHaveBeenCalledTimes(2);
});

it("keeps the question of a reply, with a cost only for the first and a call to tell its turn by", async () => {
  vi.spyOn(api, "workChecks").mockResolvedValue(viewOf());
  const keep = vi.spyOn(api, "keepCheck").mockResolvedValue(viewOf(check()));
  const { result } = renderHook(() => useWorkChecks(work, "p"));
  const said = (id: string, role: string, text: string) => ({ id, kind: "text", role, text });
  const state = {
    session: { session_id: "trial-1" },
    timeline: [
      said("msg_1", "user", "Broken pot?"), { ...said("msg_2", "assistant", "New one."), turn_usage: { input_tokens: 900, output_tokens: 20 } },
      said("msg_3", "user", "Shorter"), { id: "call_1", kind: "edit", name: "edit" }, { ...said("msg_4", "assistant", "New."), turn_usage: { input_tokens: 1900, output_tokens: 9 } },
    ],
  } as unknown as ViewState;
  await act(async () => { result.current.keep?.("msg_2", state); result.current.keep?.("msg_4", state); });
  const kept = { session_id: "trial-1" };
  expect(keep.mock.calls.map((call) => call[2])).toEqual([
    { ...kept, prompt: "Broken pot?", answer: "New one.", tokens: 920 },
    { ...kept, prompt: "Shorter", answer: "New.", call_id: "call_1", tokens: undefined },
  ]);
});

import { describe, expect, it } from "vitest";
import type { TimelineItem } from "../../types";
import { latestPlanCall, narrationIds, segmentTimeline, stepCategory, stepFromItem, summarizeSteps, summaryCategories, suggestionsLast } from "./steps";
import { turnKeys } from "./turnSummary";

const item = (id: string, kind: TimelineItem["kind"], extra: Partial<TimelineItem> = {}): TimelineItem => ({ id, kind, ...extra });

describe("segmentTimeline", () => {
  it("groups consecutive steps and lets messages split them", () => {
    const segments = segmentTimeline([
      item("u", "text", { role: "user", text: "go" }),
      item("r", "reasoning", { text: "think" }),
      item("a", "approval"),
      item("t1", "tool", { name: "grep", call_id: "t1" }),
      item("m", "text", { role: "assistant", text: "so far" }),
      item("t2", "shell", { name: "shell", call_id: "t2" }),
    ]);
    expect(segments.map((segment) => segment.type === "item" ? segment.item.id : segment.steps.map((step) => step.key))).toEqual([
      "u", ["r", "tool:t1"], "m", ["tool:t2"],
    ]);
  });

  it("keeps a resolved allow line in the transcript", () => {
    const segments = segmentTimeline([
      item("t1", "tool", { name: "grep", call_id: "t1" }),
      item("a", "approval", { phase: "approved", decision: "allow", interaction: { request_id: "a", kind: "permission", command: "ls" } }),
      item("t2", "shell", { name: "shell", call_id: "t2" }),
    ]);
    expect(segments.map((segment) => segment.type === "item" ? segment.item.id : segment.steps.map((step) => step.key))).toEqual([
      ["tool:t1"], "a", ["tool:t2"],
    ]);
  });

  it("keeps a question out of the surrounding steps", () => {
    const segments = segmentTimeline([
      item("r", "reasoning", { text: "think" }),
      item("q", "tool", { name: "ask_user", call_id: "q" }),
      item("t1", "tool", { name: "grep", call_id: "t1" }),
      item("t2", "tool", { name: "read", call_id: "t2" }),
    ]);
    expect(segments.map((segment) => segment.type === "item" ? segment.item.id : segment.steps.map((step) => step.key))).toEqual([
      ["r"], ["tool:q"], ["tool:t1", "tool:t2"],
    ]);
  });

  it("keeps each edit out of the surrounding steps so its diff stays in view", () => {
    const segments = segmentTimeline([
      item("t1", "tool", { name: "read", call_id: "t1" }),
      item("t2", "tool", { name: "grep", call_id: "t2" }),
      item("e1", "edit", { name: "edit", call_id: "e1" }),
      item("e2", "tool", { name: "write_file", call_id: "e2" }),
      item("t3", "shell", { name: "shell", call_id: "t3" }),
    ]);
    expect(segments.map((segment) => segment.type === "item" ? segment.item.id : segment.steps.map((step) => step.key))).toEqual([
      ["tool:t1", "tool:t2"], ["tool:e1"], ["tool:e2"], ["tool:t3"],
    ]);
  });

  it("counts an edit that failed among the steps, but not one the person refused", () => {
    const refused = { ok: false, data: { permission: { decision: "deny", source: "approval" } } };
    const segments = segmentTimeline([
      item("t1", "tool", { name: "read", call_id: "t1" }),
      item("e1", "edit", { name: "edit", call_id: "e1", phase: "failed" }),
      item("e2", "edit", { name: "edit", call_id: "e2", phase: "failed", result: refused }),
      item("e3", "edit", { name: "edit", call_id: "e3", phase: "succeeded" }),
    ]);
    expect(segments.map((segment) => segment.type === "item" ? segment.item.id : segment.steps.map((step) => step.key))).toEqual([
      ["tool:t1", "tool:e1"], ["tool:e2"], ["tool:e3"],
    ]);
  });
});

describe("summarizeSteps", () => {
  it("counts each kind of tool call, failures and time", () => {
    const steps = [
      item("r", "reasoning", { duration_ms: 500 }),
      item("d", "tool", { name: "ls", phase: "succeeded", duration_ms: 20 }),
      item("f1", "tool", { name: "read", phase: "succeeded" }),
      item("f2", "tool", { name: "read", phase: "succeeded" }),
      item("g", "tool", { name: "glob_files", phase: "succeeded" }),
      item("s", "shell", { name: "shell", phase: "failed", duration_ms: 1000 }),
      item("o", "tool", { name: "shell_output", phase: "succeeded" }),
      item("e", "edit", { name: "edit", phase: "running" }),
      item("p", "tool", { name: "update_plan", phase: "succeeded" }),
    ].map(stepFromItem);
    const summary = summarizeSteps(steps);
    expect(summaryCategories(summary)).toEqual([["directories", 1], ["reads", 2], ["searches", 1], ["commands", 1], ["background", 1], ["edits", 1], ["plans", 1]]);
    expect(summary).toMatchObject({ reasoning: 1, failed: 1, running: true, durationMs: 1520 });
  });
});

describe("summarizeSteps", () => {
  it("does not count a plan update the plan rules turned down as a failure", () => {
    const rejected = { ok: false, err: "step_2 is in progress. Finish, block, or skip it before starting step_4.", display: { objective: "g", steps: [], rejected: { code: "plan.step_busy", params: {} } } };
    const steps = [
      stepFromItem(item("p", "tool", { name: "update_plan", phase: "failed", result: rejected })),
      stepFromItem(item("s", "shell", { name: "shell", phase: "failed" })),
    ];
    expect(summarizeSteps(steps).failed).toBe(1);
  });

  it("does not say that a failed edit changed a file", () => {
    const steps = ["failed", "succeeded"].map((phase, index) => stepFromItem(item(`e${index}`, "edit", { name: "edit", phase })));
    expect(summarizeSteps(steps)).toMatchObject({ counts: { edits: 1 }, failed: 1 });
  });
});

describe("stepCategory", () => {
  it("keeps web, memory and plan tools out of code search", () => {
    const names = ["grep", "glob", "web_search", "http_request", "browser_open", "memory_search", "memory_read", "knowledge_search", "memory_write", "update_plan", "replan", "ask_user", "create_schedule", "mcp_tool"];
    const steps = names.map((name) => stepFromItem(item(name, "tool", { name })));
    expect(steps.map(stepCategory)).toEqual(["searches", "searches", "web", "web", "browser", "memory", "memory", "memory", "memory", "plans", "plans", "tools", "tools", "tools"]);
  });
});


describe("latestPlanCall", () => {
  it("picks the last plan update that went through, skipping turned-down ones", () => {
    const steps = [
      stepFromItem(item("p1", "tool", { name: "update_plan", phase: "succeeded" })),
      stepFromItem(item("r", "shell", { name: "shell", phase: "succeeded" })),
      stepFromItem(item("p2", "tool", { name: "update_plan", phase: "succeeded" })),
      stepFromItem(item("p3", "tool", { name: "update_plan", phase: "failed" })),
    ];
    expect(latestPlanCall(steps)).toBe("p2");
    expect(latestPlanCall(steps.slice(1, 2))).toBeUndefined();
  });
});

describe("narrationIds", () => {
  it("keeps an answer in view when something woke the agent afterwards", () => {
    const items = [
      item("a", "text", { role: "assistant", text: "Looking." }),
      item("t1", "shell", { name: "shell", call_id: "t1" }),
      item("b", "text", { role: "assistant", text: "Done." }),
      item("w", "wake", { name: "command", text: "npm run dev" }),
      item("t2", "shell", { name: "shell_output", call_id: "t2" }),
      item("c", "text", { role: "assistant", text: "That was the old server." }),
    ];
    const keys = turnKeys([item("u", "text", { role: "user" }), ...items]).slice(1);
    expect([...narrationIds(items, keys)]).toEqual(["a"]);
  });

  it("marks text with a step after it in the same turn, and live text while live steps follow", () => {
    const items = [
      item("u", "text", { role: "user", turn_id: "t1" }),
      item("a", "text", { role: "assistant", turn_id: "t1" }),
      item("p", "tool", { name: "update_plan", turn_id: "t1" }),
      item("b", "text", { role: "assistant", turn_id: "t1" }),
      item("u2", "text", { role: "user", turn_id: "t2" }),
      item("c", "text", { role: "assistant", turn_id: "t2" }),
    ];
    const keys = items.map((entry) => entry.turn_id);
    expect([...narrationIds(items, keys)]).toEqual(["a"]);
    expect([...narrationIds(items, keys, { key: "t2", steps: true })].sort()).toEqual(["a", "c"]);
  });
});

it("shows a suggested block under the words it belongs to, once the turn is over", () => {
  const cut = segmentTimeline([
    { id: "c1", kind: "tool", name: "suggest_blocks", call_id: "c1", phase: "succeeded" },
    { id: "r1", kind: "text", role: "assistant", text: "I cannot look that up." },
  ]);
  const ids = (running: boolean) => suggestionsLast(cut, running).map((segment) => (
    segment.type === "item" ? segment.item.id : segment.steps[0].item?.id));
  expect(ids(false)).toEqual(["r1", "c1"]);
  expect(ids(true)).toEqual(["r1"]);
});

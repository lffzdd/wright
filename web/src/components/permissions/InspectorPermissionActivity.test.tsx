import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { TimelineItem, ViewState } from "../../types";
import { InspectorPermissionActivity } from "./InspectorPermissionActivity";

afterEach(cleanup);

const audit = { decision: "allow", source: "approval", decided_at: 1 };
const shell: TimelineItem = { id: "call-1", call_id: "call-1", kind: "shell", name: "shell", phase: "succeeded",
  arguments: { command: "npm test" }, result: { ok: true, permission_audit: audit } };
const spawn: TimelineItem = { id: "call-2", call_id: "call-2", kind: "tool", name: "spawn_agent", phase: "succeeded",
  arguments: { title: "Read routes", task: "x" }, result: { ok: true, permission_audit: audit } };
const answer = (id: string, tool_name: string, more = {}): TimelineItem => ({ id, kind: "approval", phase: "approved",
  decision: "always", interaction: { request_id: id, kind: "permission", tool_name, subject: tool_name, ...more } });
const show = (timeline: TimelineItem[]) => {
  const onShow = vi.fn();
  const state = { session: { session_id: "s" }, timeline, pending_interactions: [],
    subagents: [{ task_id: "task-1", parent_id: null, tool_call_id: "call-2" },
      { task_id: "task-2", parent_id: "task-1", tool_call_id: "inner" }] } as unknown as ViewState;
  render(<InspectorPermissionActivity state={state} sessionId="s" onShow={onShow} />);
  return onShow;
};

it("leads from a decision to its call in the conversation", () => {
  const onShow = show([shell, spawn]);
  fireEvent.click(screen.getByRole("button", { name: /npm test/ }));
  expect(onShow).toHaveBeenLastCalledWith("call-1", undefined);
  fireEvent.click(screen.getByRole("button", { name: /Read routes/ }));
  expect(onShow).toHaveBeenLastCalledWith("call-2", "task-1");
});

it("leads to a call that still runs, and says when the answer saved a rule", () => {
  const onShow = show([{ ...shell, phase: "running", result: null, approval: "always" }]);
  expect(screen.getAllByRole("listitem")).toHaveLength(1);
  expect(screen.getByRole("listitem").textContent).toContain("Saved approval");
  fireEvent.click(screen.getByRole("button", { name: /npm test/ }));
  expect(onShow).toHaveBeenLastCalledWith("call-1", undefined);
});

it("leads a subagent's own approval to the card it runs in", () => {
  const onShow = show([answer("ask-3", "write", { subject: "a.py", agent_task_id: "task-2" })]);
  fireEvent.click(screen.getByRole("button", { name: /a\.py/ }));
  expect(onShow).toHaveBeenLastCalledWith("call-2", "task-1");
});

it("is plain text when no call in the conversation is its own", () => {
  show([answer("ask-4", "shell")]);
  expect(screen.getByRole("listitem").querySelector("button")).toBeNull();
});

it("shows what the reviewer of auto mode decided, and why", () => {
  const reviewed = (id: string, decision: "allow" | "block", reason: string): TimelineItem => ({
    ...shell, id, call_id: id, phase: decision === "allow" ? "succeeded" : "failed",
    result: { ok: decision === "allow", permission_audit: {
      decision: decision === "allow" ? "allow" : "deny", source: "auto_review", decided_at: 1,
      review: { decision, code: decision === "allow" ? "permission.auto_allowed" : "permission.auto_blocked", params: { reason }, reason },
    } },
  });
  show([reviewed("a", "allow", "runs the tests"), reviewed("b", "block", "deletes the backups")]);
  const [first, second] = screen.getAllByRole("listitem").map((row) => row.textContent)
    .sort((a, b) => Number(a?.includes("backups")) - Number(b?.includes("backups")));
  expect(first).toContain("Allowed by auto review");
  expect(first).toContain("runs the tests");
  expect(second).toContain("Blocked by the auto reviewer: deletes the backups");
  expect(second).not.toContain("Allowed by auto review");
});

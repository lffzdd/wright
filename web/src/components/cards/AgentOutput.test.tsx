import { cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, expect, it } from "vitest";
import { setLocale } from "../../i18n";
import { ToolCard } from "./ToolCard";

beforeEach(() => setLocale("en"));
afterEach(() => { cleanup(); setLocale("en"); });

// A short task and answer used to fall through to raw JSON; the layout must not depend on length.
const finished = {
  agent_task_id: "a00016fb915", status: "completed", terminal: true, parent_agent_task_id: null, children: [],
  depth: 1, description: "Only check that spawn_agent works.", result: "It works.", error: "",
  usage: { prompt_tokens: 11636, completion_tokens: 113, total_tokens: 11749 }, steps_used: 3, step_budget: 20,
  cancel_requested: false, cancel_reason: "",
};

function open(name: string, data: unknown) {
  const view = render(<ToolCard name={name} phase="succeeded" output={JSON.stringify(data)} />);
  fireEvent.click(view.container.querySelector(".tool-head") as HTMLElement);
  return view.container;
}

it("lays out a short spawn_agent result as task and fields, leaving the answer to the subagent card", () => {
  const card = open("spawn_agent", finished);
  expect(card.querySelector(".agent-output")).toBeTruthy();
  expect(card.querySelector(".agent-output-task")?.textContent).toBe("Only check that spawn_agent works.");
  const fields = [...card.querySelectorAll(".so-field")].map((field) => field.textContent);
  expect(fields).toEqual(["StatusCompleted", "Steps3/20 steps", "Usage12k tokens", "Task IDa00016fb915"]);
  expect(card.querySelector(".agent-output .markdown-body")).toBeNull();
  expect(card.querySelector(".so-raw")).toBeTruthy();
});

it("shows the answer itself for wait_agent, which has no card of its own", () => {
  const card = open("wait_agent", { ...finished, result: "All **good**.", wait_completed: true });
  expect(card.querySelector(".agent-output .markdown-body strong")?.textContent).toBe("good");
});

it("shows a running spawn's note and leaves other tools' JSON alone", () => {
  const card = open("spawn_agent", { ...finished, status: "running", terminal: false, result: "",
    message: "Delegation is running in the background." });
  expect(card.textContent).toContain("Running");
  expect(card.querySelector(".agent-output-note")?.textContent).toBe("Delegation is running in the background.");
  cleanup();
  const other = open("get_memory", { agent_task_id: "x", status: "completed" });
  expect(other.querySelector(".agent-output")).toBeNull();
});

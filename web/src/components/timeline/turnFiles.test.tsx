import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { FileContext } from "../code/openFile";
import type { TimelineItem, TurnChanges } from "../../types";
import { TurnFooter } from "./TurnFooter";
import { summarizeTurns } from "./turnSummary";

const edit = (id: string, file: string, additions: number, deletions: number): TimelineItem => ({
  id, call_id: id, kind: "edit", name: "edit", phase: "succeeded", arguments: { file },
  result: { ok: true, display: { additions, deletions } },
});
const turn = (steps: TimelineItem[], changes?: TurnChanges): TimelineItem[] => [
  { id: "msg_1", kind: "text", role: "user", text: "go" }, ...steps,
  { id: "msg_2", kind: "text", role: "assistant", text: "done", ...(changes ? { turn_changes: changes } : {}) },
];
const only = (items: TimelineItem[]) => [...summarizeTurns(items).values()][0];
const file = (path: string, more = {}) => ({ path, kind: "modify", additions: 1, deletions: 0, ...more });

it("takes the server's record over adding up the edits, so commands count and rework does not", () => {
  const steps = [edit("a", "db.py", 9, 1), edit("b", "db.py", 3, 8), edit("c", "/etc/elsewhere.conf", 2, 0)];
  expect(only(turn(steps))).toMatchObject({ files: 2, additions: 14, deletions: 9 });
  const summary = only(turn(steps, { count: 2, additions: 4, deletions: 1, files: [
    file("db.py", { additions: 4, deletions: 1 }), file("notes.db", { additions: 0, binary: true }),
  ] }));
  expect(summary).toMatchObject({ files: 3, additions: 6, deletions: 1 });
  expect(summary.fileChanges?.map(({ path }) => path)).toEqual(["db.py", "notes.db", "/etc/elsewhere.conf"]);
});

it("lists nothing when the turn put everything back", () => {
  const summary = only(turn([edit("a", "db.py", 1, 0)], { count: 0, additions: 0, deletions: 0, files: [] }));
  expect(summary.files).toBe(0);
  expect(summary.fileChanges).toBeUndefined();
});

it("says what happened to a file without lines, and folds a long list", () => {
  const files = [
    file("gone.txt", { kind: "delete", additions: 0, deletions: 4 }), file("notes.db", { additions: 0, binary: true }),
    ...Array.from({ length: 8 }, (_, index) => file(`src/${index}.ts`)),
  ];
  const summary = only(turn([], { count: 10, additions: 8, deletions: 4, files }));
  const { container } = render(<TurnFooter summary={summary} />);
  expect(container.querySelector(".sum-head")?.textContent).toContain("Modified 10 files");
  expect(screen.getByRole("button", { name: "gone.txt Deleted" })).toHaveProperty("disabled", true);
  expect(screen.getByRole("button", { name: "notes.db Binary" })).toBeTruthy();
  expect(container.querySelectorAll(".sum-row:not(.sum-more)")).toHaveLength(6);
  fireEvent.click(screen.getByRole("button", { name: "Show 4 more files" }));
  expect(container.querySelectorAll(".sum-row")).toHaveLength(10);
});

it("shows the pictures a turn made, unless the reply already draws them", () => {
  const files = [file("out/sales chart.png", { kind: "add", additions: 0, binary: true })];
  const summary = only(turn([], { count: 1, additions: 0, deletions: 0, files }));
  const footer = (reply: string) => <FileContext.Provider value={{ resolve: () => null, pictureUrl: (path) => `/p/${path}` }}>
    <TurnFooter summary={summary} reply={reply} />
  </FileContext.Provider>;
  const { container, rerender } = render(footer("Saved."));
  expect(container.querySelector(".sum-pictures img")?.getAttribute("src")).toBe("/p/out/sales chart.png");
  expect(container.querySelector(".sum-head")?.textContent).not.toContain("+0");
  rerender(footer("![Sales](out/sales%20chart.png)"));
  expect(container.querySelector(".sum-pictures")).toBeNull();
  rerender(footer("Saved."));
  fireEvent.error(container.querySelector(".sum-pictures img")!);
  expect(container.querySelector(".sum-pictures")).toBeNull();
});

it("compresses a single modified file into one compact row without repeating line stats", () => {
  const files = [file("src/worker.py", { additions: 12, deletions: 3 })];
  const summary = only(turn([], { count: 1, additions: 12, deletions: 3, files }));
  const { container } = render(<TurnFooter summary={summary} />);
  expect(container.querySelector(".sum.sum-one .sum-single")).toBeTruthy();
  expect(container.querySelectorAll(".sum-row")).toHaveLength(0);
  expect(container.querySelectorAll(".add-n")).toHaveLength(1);
  expect(container.querySelector(".sum-path")?.textContent).toBe("src/worker.py");
});

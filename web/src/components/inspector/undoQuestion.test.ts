import { expect, it } from "vitest";
import { t } from "../../i18n";
import { undoQuestion } from "./undoQuestion";

const row = (path: string, tool: string) => ({ review: { path, state: "task", calls: [{ tool_name: tool }] } });

it("asks about one file by name, and warns when a command changed it", () => {
  const edited = undoQuestion([row("a.ts", "edit")], ["a.ts"], t);
  expect(edited.title).toBe("Undo the changes to a.ts?");
  expect(edited.message).not.toContain("saved yourself");
  expect(undoQuestion([row("a.ts", "shell")], ["a.ts"], t).message).toContain("saved yourself");
});

it("lists several files and says that they go back together", () => {
  const { title, message } = undoQuestion([row("a.ts", "edit"), row("b.ts", "edit")], ["a.ts", "b.ts"], t);
  expect(title).toBe("Undo the changes to 2 files?");
  expect(message).toContain("a.ts\nb.ts");
  expect(message).toContain("none is undone");
});

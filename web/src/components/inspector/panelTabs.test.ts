import { afterEach, expect, it } from "vitest";
import {
  closeTab, loadTabs, replaceTab, NO_TABS, saveTabs, showTab, splitTabs, syncShells, type PanelTabs, type TabId,
} from "./panelTabs";

const after = (...ids: TabId[]) => ids.reduce(showTab, NO_TABS);
const seen = ({ open, active, lower }: PanelTabs) => ({ open, active, lower });
afterEach(() => localStorage.clear());

it("opens each tab once and goes back to it", () => {
  expect(seen(after("changes", "files", "changes"))).toEqual({ open: ["changes", "files"], active: "changes", lower: null });
});

it("returns to what was looked at before when a tab closes, and never closes the overview", () => {
  const tabs = after("changes", "file:a.ts", "context", "changes");
  expect(closeTab(tabs, "changes").active).toBe("context");
  expect(closeTab(tabs, "file:a.ts").active).toBe("changes");
  expect(closeTab(after("changes"), "changes")).toEqual(NO_TABS);
  expect(closeTab(tabs, "task")).toBe(tabs);
});

it("puts any tab under another, and swaps the two when the lower one is chosen", () => {
  const split = splitTabs(after("changes"), "shell:1");
  expect(seen(split)).toEqual({ open: ["changes", "shell:1"], active: "changes", lower: "shell:1" });
  expect(seen(showTab(split, "shell:1"))).toMatchObject({ active: "shell:1", lower: "changes" });
  // Another tab takes the upper half only.
  expect(seen(showTab(split, "files"))).toMatchObject({ active: "files", lower: "shell:1" });
  expect(splitTabs(split, null).lower).toBeNull();
});

it("moves the active tab down by bringing back the one before it", () => {
  expect(seen(splitTabs(after("changes", "files"), "files"))).toMatchObject({ active: "changes", lower: "files" });
  expect(splitTabs(NO_TABS, "task")).toBe(NO_TABS);
});

it("never shows one tab in both halves", () => {
  const overviewBelow = splitTabs(after("changes"), "task");
  expect(seen(closeTab(overviewBelow, "changes"))).toEqual({ open: [], active: "task", lower: null });
  expect(closeTab(splitTabs(after("changes"), "files"), "files").lower).toBeNull();
});

it("follows the shells there are", () => {
  const tabs = after("shell:1", "changes", "shell:2");
  expect(seen(syncShells(tabs, ["2", "3"]))).toEqual({ open: ["changes", "shell:2", "shell:3"], active: "shell:2", lower: null });
  expect(syncShells(tabs, []).active).toBe("changes");
  expect(syncShells(tabs, ["1", "2"])).toBe(tabs);
});

it("remembers each session's tabs, and forgets one that has none left", () => {
  saveTabs("a", after("changes"));
  saveTabs("b", after("files"));
  expect(loadTabs("a").active).toBe("changes");
  saveTabs("a", NO_TABS);
  expect(loadTabs("a")).toEqual(NO_TABS);
  expect(loadTabs("b").active).toBe("files");
  localStorage.setItem("wright.inspector.tabs", '{"b":{"open":3}}');
  expect(loadTabs("b")).toEqual(NO_TABS);
});

it("moves a page tab to another address in its place", () => {
  const tabs = { open: ["files", "page:", "context"], active: "page:", lower: "context", recent: ["files"] } as PanelTabs;
  const moved = replaceTab(tabs, "page:", "page:http://localhost:1/");
  expect(moved).toEqual({ ...tabs, open: ["files", "page:http://localhost:1/", "context"], active: "page:http://localhost:1/" });
  // A page that has a tab already is not opened twice.
  const again = replaceTab(showTab(moved, "page:"), "page:", "page:http://localhost:1/");
  expect(again.open).toEqual(["files", "page:http://localhost:1/", "context"]);
  expect(again.active).toBe("page:http://localhost:1/");
});

it("splits overview against an opened shell when recent is empty, and merges active-to-lower page replace", () => {
  const withShell = syncShells(NO_TABS, ["1"]);
  expect(seen(splitTabs(withShell, "task"))).toEqual({ open: ["shell:1"], active: "shell:1", lower: "task" });

  const splitPage: PanelTabs = {
    open: ["page:http://localhost:1/", "page:http://localhost:2/"],
    active: "page:http://localhost:1/",
    lower: "page:http://localhost:2/",
    recent: [],
  };
  expect(seen(replaceTab(splitPage, "page:http://localhost:1/", "page:http://localhost:2/"))).toEqual({
    open: ["page:http://localhost:2/"],
    active: "page:http://localhost:2/",
    lower: null,
  });
});

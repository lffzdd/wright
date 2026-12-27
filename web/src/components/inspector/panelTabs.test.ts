import { afterEach, expect, it } from "vitest";
import { groupsOf, placeNodes, sideAt } from "./panelLayout";
import {
  canMoveTab, closeTab, focusedGroup, focusGroup, loadTabs, moveTab, NO_TABS, openTabs, replaceTab, resizeSplit,
  saveTabs, shownTabs, showTab, syncShells, type PanelTabs, type TabId,
} from "./panelTabs";

const after = (...ids: TabId[]) => ids.reduce(showTab, NO_TABS);
/** Each group's tabs, the one on view marked, and the group in use in capitals. */
const seen = (tabs: PanelTabs) => groupsOf(tabs.root).map((group) => {
  const text = group.tabs.map((id) => (id === group.active ? `[${id}]` : id)).join(" ");
  return group.id === tabs.focus ? `> ${text}` : text;
});
const active = (tabs: PanelTabs) => focusedGroup(tabs).active;
const store = (value: unknown) => localStorage.setItem("wright.inspector.tabs", JSON.stringify({ s: value }));
afterEach(() => localStorage.clear());

it("opens each tab once and goes back to it", () => {
  expect(seen(after("changes", "files", "changes"))).toEqual(["> task [changes] files"]);
});

it("returns to what was looked at before when a tab closes, and never closes the overview", () => {
  const tabs = after("changes", "file:a.ts", "context", "changes");
  expect(active(closeTab(tabs, "changes"))).toBe("context");
  expect(active(closeTab(tabs, "file:a.ts"))).toBe("changes");
  expect(closeTab(after("changes"), "changes")).toEqual(NO_TABS);
  expect(closeTab(tabs, "task")).toBe(tabs);
});

it("puts a tab at another place in its strip, with the overview always first", () => {
  const tabs = after("changes", "files", "context");
  expect(seen(moveTab(tabs, "context", { group: "g1", index: 1 }))).toEqual(["> task [context] changes files"]);
  // Places are counted before the tab is taken out.
  expect(seen(moveTab(tabs, "changes", { group: "g1", index: 3 }))).toEqual(["> task files [changes] context"]);
  expect(seen(moveTab(tabs, "files", { group: "g1", index: 0 }))).toEqual(["> task [files] changes context"]);
  expect(seen(moveTab(tabs, "task", { group: "g1", index: 3 }))).toEqual(["> [task] changes files context"]);
  expect(canMoveTab(tabs, "context", { group: "g1", index: 4 })).toBe(false);
});

it.each([
  ["right", ["task [changes]", "> [files]"], { x: 0.5, y: 0, w: 0.5, h: 1 }],
  ["left", ["> [files]", "task [changes]"], { x: 0, y: 0, w: 0.5, h: 1 }],
  ["bottom", ["task [changes]", "> [files]"], { x: 0, y: 0.5, w: 1, h: 0.5 }],
  ["top", ["> [files]", "task [changes]"], { x: 0, y: 0, w: 1, h: 0.5 }],
] as const)("splits a group to the %s", (side, groups, rect) => {
  const tabs = moveTab(after("changes", "files"), "files", { group: "g1", side });
  expect(seen(tabs)).toEqual(groups);
  expect(placeNodes(tabs.root).groups.find(({ group }) => group.active === "files")?.rect).toEqual(rect);
});

it("goes on in the group last used, and a tab that is open is shown where it is", () => {
  const split = moveTab(after("changes", "files"), "files", { group: "g1", side: "right" });
  expect(seen(showTab(split, "context"))).toEqual(["task [changes]", "> files [context]"]);
  expect(seen(showTab(focusGroup(split, "g1"), "context"))).toEqual(["> task changes [context]", "[files]"]);
  expect(seen(showTab(split, "task"))).toEqual(["> [task] changes", "[files]"]);
});

it("ends a split when its last tab leaves, by closing or by moving", () => {
  const split = moveTab(after("changes", "files"), "files", { group: "g1", side: "bottom" });
  expect(seen(closeTab(split, "files"))).toEqual(["> task [changes]"]);
  expect(seen(moveTab(split, "files", { group: "g1", index: 1 }))).toEqual(["> task [files] changes"]);
  const three = moveTab(showTab(split, "context"), "context", { group: "g2", side: "right" });
  expect(seen(three)).toEqual(["task [changes]", "[files]", "> [context]"]);
  expect(placeNodes(closeTab(three, "files").root).groups.map(({ rect }) => rect)).toEqual([
    { x: 0, y: 0, w: 1, h: 0.5 }, { x: 0, y: 0.5, w: 1, h: 0.5 }]);
  // A group's only tab cannot be split off from it.
  expect(canMoveTab(split, "files", { group: "g2", side: "right" })).toBe(false);
  expect(moveTab(NO_TABS, "task", { group: "g1", side: "right" })).toBe(NO_TABS);
});

it("shares the room as the bar between two groups is moved", () => {
  const split = moveTab(after("changes"), "changes", { group: "g1", side: "right" });
  expect(placeNodes(resizeSplit(split, "s1", 0.7).root).groups[0].rect.w).toBe(0.7);
  expect(placeNodes(resizeSplit(split, "s1", 0.01).root).groups[0].rect.w).toBe(0.2);
});

it("takes the nearest side near an edge, and none in the middle", () => {
  const box = { left: 100, top: 50, width: 400, height: 200 };
  expect(sideAt(120, 150, box)).toBe("left");
  expect(sideAt(480, 150, box)).toBe("right");
  expect(sideAt(300, 60, box)).toBe("top");
  expect(sideAt(300, 240, box)).toBe("bottom");
  expect(sideAt(300, 150, box)).toBeNull();
});

it("follows the shells there are", () => {
  const tabs = after("shell:1", "changes", "shell:2");
  expect(seen(syncShells(tabs, ["2", "3"]))).toEqual(["> task changes [shell:2] shell:3"]);
  expect(active(syncShells(tabs, []))).toBe("changes");
  expect(syncShells(tabs, ["1", "2"])).toBe(tabs);
});

it("remembers each session's tabs and splits, and forgets one that has none left", () => {
  const split = moveTab(after("changes", "files"), "files", { group: "g1", side: "right" });
  saveTabs("a", split);
  saveTabs("b", after("files"));
  expect(loadTabs("a")).toEqual(split);
  saveTabs("a", NO_TABS);
  expect(loadTabs("a")).toEqual(NO_TABS);
  expect(active(loadTabs("b"))).toBe("files");
});

it.each([{ open: 3 }, { root: { id: "g1" }, focus: "g1", recent: [] }, null,
  { root: { id: "g1", tabs: ["files"], active: "files" }, focus: "g1", recent: [] },
])("starts over with what it cannot read: %j", (value) => {
  store(value);
  expect(loadTabs("s")).toEqual(NO_TABS);
});

it("takes over the tabs of the time when one could sit under another", () => {
  store({ open: ["changes", "files", "aside"], active: "aside", lower: "files", recent: ["changes"] });
  expect(seen(loadTabs("s"))).toEqual(["> task changes [aside:s-side]", "[files]"]);
  store({ open: ["changes"], active: "changes", lower: "task", recent: [] });
  expect(seen(loadTabs("s"))).toEqual(["> [changes]", "[task]"]);
});

it("moves a page tab to another address in its place", () => {
  const tabs = after("files", "page:", "context", "page:");
  const moved = replaceTab(tabs, "page:", "page:http://localhost:1/");
  expect(seen(moved)).toEqual(["> task files [page:http://localhost:1/] context"]);
  // A page that has a tab already is not opened twice.
  const again = replaceTab(showTab(moved, "page:"), "page:", "page:http://localhost:1/");
  expect(openTabs(again)).toEqual(["files", "page:http://localhost:1/", "context"]);
  expect(shownTabs(again)).toEqual(["page:http://localhost:1/"]);
});

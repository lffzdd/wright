import { describe, expect, it } from "vitest";
import {
  alone, dropped, joined, shownIn, type Hand, type Spot,
} from "./components/panels/settings/blocks/layout";
import { fixedTokens, shares, withSearch, withTools } from "./blocks";
import type { BlocksView, BlockView } from "./types";

const block = (id: string, tokens: number, more: Partial<BlockView> = {}): BlockView => ({
  id, group: "code", tokens, prompt_tokens: 0, tools: [], switch: "", needs: "", ...more,
});
const view: BlocksView = {
  blocks: [block("plan", 600), block("memory", 3000), block("agents", 1000), block("images", 0, { needs: "model" }),
    block("knowledge", 100, { switch: "knowledge.enabled" })],
  on: ["memory", "plan", "agents"], preset: "all",
  presets: { bare: [], minimal: ["shell"], coding: ["plan", "agents"], all: ["plan", "memory", "agents", "images", "knowledge"] },
  basic: { tokens: 2000, prompt_tokens: 500, tools: [] }, lookup: { tokens: 400, blocks: ["agents"] },
};

it("adds up what every request holds, with the shared part once", () => {
  expect(fixedTokens(view)).toBe(2000 + 400 + 4600);
  expect(fixedTokens(view, [])).toBe(2000);
  // A short tool is looked up along with others, and sent as it is without them.
  const short = { ...view, lookup: { ...view.lookup, in_full: { plan: 50 } } };
  expect(fixedTokens(short)).toBe(fixedTokens(view));
  expect(fixedTokens(short, ["plan"])).toBe(2650);
});

it("searches with its own tools where no commands can", () => {
  const search = [{ name: "grep", tokens: 120 }, { name: "glob", tokens: 80 }];
  const reading = { ...view, search, blocks: [block("read", 300, { tools: [{ name: "read", tokens: 300 }] }), block("shell", 500)] };
  const tools = (on: string[]) => withSearch(reading, on)[0].tools.map(({ name }) => name);
  expect(tools(["read"])).toEqual(["read", "grep", "glob"]);
  // With commands they are still listed, and say that they add nothing.
  expect(tools(["read", "shell"])).toEqual(["read", "grep", "glob"]);
  expect(withSearch(reading, ["read", "shell"])[0].tools.map(({ covered }) => Boolean(covered))).toEqual([false, true, true]);
  expect(fixedTokens(reading, ["read"])).toBe(2500);
  expect(fixedTokens(reading, ["read", "shell"])).toBe(2800);
  expect(fixedTokens(reading, ["shell"])).toBe(2500);
  const off = withTools(reading, ["grep"], false);
  expect(fixedTokens(off, ["read"])).toBe(2380);
  expect(withSearch(off, ["read"])[0].tools[1]).toMatchObject({ name: "grep", off: "grep" });
});

it("takes a tool off its block at once, and puts it back", () => {
  const tools = [{ name: "shell_output", tokens: 100 }, { name: "shell_kill", tokens: 40 }];
  const whole = { ...view, blocks: [block("plan", 600, { tools })] };
  const off = withTools(whole, ["shell_kill"], false);
  expect(off.blocks[0]).toMatchObject({ tokens: 560, tools: [{ name: "shell_output" }, { off: "shell_kill" }] });
  expect(withTools(off, ["shell_kill"], false).blocks[0].tokens).toBe(560);
  expect(withTools(off, ["shell_kill"], true).blocks[0]).toEqual(whole.blocks[0]);
});

describe("where blocks stand", () => {
  const files = { name: "@files", blocks: ["read", "edit"] };
  const one = (id: string) => ({ name: "", blocks: [id] });
  const columns = [[files, one("shell")], [one("web"), one("plan")]];
  const ready = ["read", "edit", "shell", "web", "plan"];
  const on = ["read", "edit", "shell"];
  const names = (some: typeof columns) => some.map((places) => places.map(({ blocks }) => blocks.join(" ")));

  it("shows a group above as soon as any of it is on, and below everything in its place", () => {
    const shown = (area: "board" | "tray") => shownIn(area, columns, ["read", "web"])
      .map((places) => places.map(({ kind, ids }) => `${kind} ${ids.join(" ")}`));
    expect(shown("board")).toEqual([["group read edit"], ["single web"]]);
    expect(shown("tray")).toEqual([["group read edit", "single shell"], ["single web", "single plan"]]);
  });

  it("turns off what is dragged down, and on what is dragged up, in its place where the board has no columns", () => {
    const down = dropped({ on, columns }, { kind: "inside", ids: ["edit"], from: "board" }, { area: "tray", column: 1 }, ready);
    expect(down).toEqual({ on: ["read", "shell"], columns });
    const up = dropped({ ...down }, { kind: "inside", ids: ["edit"], from: "tray" }, { area: "board", column: -1 }, ready);
    expect(up).toEqual({ on: ["read", "shell", "edit"], columns });
    // A group goes as one, without what has to be set up first.
    const group = { kind: "group", ids: files.blocks, from: "tray" } as const;
    const set = dropped({ on: [], columns }, group, { area: "board", column: -1 }, ["read"]);
    expect(set).toEqual({ on: ["read"], columns });
    // Taken up again, what is on stays as it is.
    expect(dropped({ on, columns }, group, { area: "board", column: 0 }, ready).on).toBe(on);
  });

  it("puts a block where it is let go on the board too", () => {
    const read: Hand = { kind: "inside", ids: ["read"], from: "board" };
    const out = dropped({ on, columns }, read, { area: "board", column: 1, before: "web" }, ready);
    expect(out.on).toBe(on);
    expect(names(out.columns)).toEqual([["edit", "shell"], ["read", "web", "plan"]]);
    // From below it goes on as well.
    const plan: Hand = { kind: "single", ids: ["plan"], from: "tray" };
    const up = dropped({ on, columns }, plan, { area: "board", column: 0, into: "read", before: "edit" }, ready);
    expect(up.on).toEqual([...on, "plan"]);
    expect(names(up.columns)).toEqual([["read plan edit", "shell"], ["web"]]);
    // One that cannot be on stays where it is.
    expect(dropped({ on, columns }, plan, { area: "board", column: 0 }, ["read"])).toEqual({ on, columns });
  });

  it("changes places and groups without turning anything on or off", () => {
    const at = (hand: Hand, spot: Spot) => {
      const next = dropped({ on, columns }, hand, spot, ready);
      expect(next.on).toBe(on);
      return next.columns;
    };
    const edit: Hand = { kind: "inside", ids: ["edit"], from: "tray" };
    // Moving a group keeps its name.
    const group: Hand = { kind: "group", ids: files.blocks, from: "tray" };
    const beside = at(group, { area: "tray", column: 1, before: "plan" });
    expect(names(beside)).toEqual([["shell"], ["web", "read edit", "plan"]]);
    expect(beside[1][1].name).toBe("@files");
    // Out of its frame it is alone, and one that is left is no group.
    expect(at(edit, { area: "tray", column: 1, before: "web" })).toEqual([[one("read"), one("shell")], [one("edit"), one("web"), one("plan")]]);
    expect(names(at(edit, { area: "tray", column: 0, into: "read", before: "read" }))[0]).toEqual(["edit read", "shell"]);
    const shell: Hand = { kind: "single", ids: ["shell"], from: "tray" };
    expect(names(at(shell, { area: "tray", column: 0, into: "read", before: "edit" }))[0]).toEqual(["read shell edit"]);
    expect(names(at(shell, { area: "tray", column: 0, before: "read" }))[0]).toEqual(["shell", "read edit"]);
    // Two that were alone are a new group.
    expect(joined(columns, ["shell"], "web")[1][0]).toEqual({ name: "", blocks: ["web", "shell"] });
    expect(names(alone(columns, "read"))[0]).toEqual(["edit", "read", "shell"]);
  });
});

it("splits the total by kind, the largest first, with the shared part on its own", () => {
  expect(shares(view).map(({ id }) => id)).toEqual(["basic", "lookup", "memory", "agents", "plan"]);
  expect(shares(view, ["plan"]).map(({ id }) => id)).toEqual(["basic", "plan"]);
});

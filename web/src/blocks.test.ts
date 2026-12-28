import { expect, it } from "vitest";
import { dropped } from "./components/panels/settings/blocks/useBrickDrag";
import { fixedTokens, presetBlocks, presetOf, savedName, shares, together, withTools } from "./blocks";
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
  project_tokens: 50, saved: [{ name: "Notes", blocks: ["memory", "plan"] }],
};

it("adds up what every request holds, with the shared part once", () => {
  expect(fixedTokens(view)).toBe(2000 + 50 + 400 + 4600);
  expect(fixedTokens(view, [])).toBe(2050);
});

it("takes a tool off its block at once, and puts it back", () => {
  const tools = [{ name: "shell_output", tokens: 100 }, { name: "shell_kill", tokens: 40 }];
  const whole = { ...view, blocks: [block("plan", 600, { tools })] };
  const off = withTools(whole, ["shell_kill"], false);
  expect(off.blocks[0]).toMatchObject({ tokens: 560, tools: [{ name: "shell_output" }, { off: "shell_kill" }] });
  expect(withTools(off, ["shell_kill"], false).blocks[0].tokens).toBe(560);
  expect(withTools(off, ["shell_kill"], true).blocks[0]).toEqual(whole.blocks[0]);
});

it("knows a set by its blocks, whatever their order", () => {
  expect(presetOf(view, [])).toBe("bare");
  expect(presetOf(view, ["agents", "plan"])).toBe("coding");
  expect(presetOf(view, ["memory"])).toBe("");
  expect(savedName(view, ["plan", "memory"])).toBe("Notes");
});

it("puts background commands on and takes them off together with commands", () => {
  expect(together([], ["background"])).toEqual(["background", "shell"]);
  expect(together(["shell", "background"], ["background", "plan"])).toEqual(["plan"]);
  expect(together(["shell"], ["read"])).toEqual(["read"]);
});

it("leaves out of a preset what is not set up or was never asked for", () => {
  expect(presetBlocks(view, "all")).toEqual(["plan", "memory", "agents"]);
});

it("puts a brick where it was let go, and takes it off beside the board", () => {
  expect(dropped(["a", "b", "c"], { id: "c", at: 0 })).toEqual(["c", "a", "b"]);
  expect(dropped(["a", "b"], { id: "x", at: 1 })).toEqual(["a", "x", "b"]);
  expect(dropped(["a", "b"], { id: "a", at: null })).toEqual(["b"]);
});

it("splits the total by kind, the largest first, with the shared part on its own", () => {
  expect(shares(view).map(({ id }) => id)).toEqual(["basic", "lookup", "project", "memory", "agents", "plan"]);
  expect(shares(view, ["plan"]).map(({ id }) => id)).toEqual(["basic", "project", "plan"]);
});

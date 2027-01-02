import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { DraftPolicy } from "../../app/useDrafts";
import { mixOf } from "../../app/useMixes";
import { useWorkActions } from "../../app/useWorkActions";
import { useWorks } from "../../app/useWorks";
import type { BlocksView, Work } from "../../types";
import { NewSessionBoard, WorkChoice } from "./WorkChoice";

const review = {
  id: "review", name: "Review", description: "", icon: "review", color: "orange", instructions: "Be strict.", instruction_tokens: 3,
  model: "", effort: "", blocks: ["plan"], works: [], knowledge: [], servers: [], skills: [], mention_tokens: 0, starters: [],
  builtin: true, changed: false,
} as Work;
const block = (id: string, needs = "") => ({ id, group: "code", tokens: 10, prompt_tokens: 0, tools: [], switch: "", needs });
const view = {
  blocks: [block("shell"), block("plan"), block("web"), block("mcp", "server")], on: ["shell", "plan", "web"], preset: "", presets: {},
  basic: { tokens: 5, prompt_tokens: 5, tools: [] }, lookup: { tokens: 0, blocks: [] },
} as unknown as BlocksView;

afterEach(() => { cleanup(); vi.restoreAllMocks(); localStorage.clear(); });

it("puts blocks on and off for the next conversation only, offers them again, and keeps them by a name", async () => {
  vi.spyOn(api, "works").mockResolvedValue({ works: [review] });
  vi.spyOn(api, "blocks").mockResolvedValue(view);
  const made = vi.spyOn(api, "newWork").mockResolvedValue({ ...review, id: "mine", name: "Mine" });
  const policy: { draftPolicy: DraftPolicy } = { draftPolicy: { interaction_mode: "agent", permission_mode: "default" } };
  const openSection = vi.fn();
  const { result } = renderHook(() => {
    const works = useWorks(true, vi.fn(), () => "p");
    return { works, actions: useWorkActions({
      works, projectKey: () => "p", model: "", page: null, clearChoices: vi.fn(), start: vi.fn(), show: vi.fn(), onError: vi.fn(), openSection }) };
  });
  await waitFor(() => expect(result.current.works.works).toHaveLength(2));
  const page = () => <>
    <WorkChoice work={result.current.works.current} mix={result.current.works.mixes.mix} open onToggle={vi.fn()} />
    <NewSessionBoard {...result.current.actions.choices} work={result.current.works.current} projectId="p" model="" /></>;
  const { rerender } = render(page());
  const click = (name: string) => { fireEvent.click(screen.getByRole("button", { name })); rerender(page()); };
  const blocks = () => result.current.works.asDraft(policy).draftPolicy.blocks;
  await screen.findByRole("button", { name: "Web and search" });
  expect(blocks()).toBeUndefined();
  click("Web and search");
  expect(blocks()).toEqual(["shell", "plan"]);
  expect(screen.getByRole("button", { name: "Choose a preset" }).textContent).toContain("Default · 1 changed");
  // Back as it was is no change.
  click("Web and search");
  expect(blocks()).toBeUndefined();
  // One that is not set up leads there.
  click("MCP servers");
  expect(openSection).toHaveBeenCalledWith("mcp");

  click("Web and search");
  await act(() => result.current.works.begin(Promise.resolve("rejected")));
  expect(blocks()).toBeDefined();
  await act(() => result.current.works.begin(Promise.resolve("accepted")));
  rerender(page());
  expect(blocks()).toBeUndefined();
  click("Review");
  expect(screen.getByRole("button", { name: "Web and search" }).getAttribute("aria-pressed")).toBe("false");
  click("Default −Web and search");
  expect(result.current.works.current.id).toBe("wright");
  expect(blocks()).toEqual(["shell", "plan"]);

  click("Save as preset");
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Mine" } });
  fireEvent.submit(screen.getByRole("textbox"));
  await waitFor(() => expect(result.current.works.current.id).toBe("mine"));
  expect(made).toHaveBeenCalledWith(expect.objectContaining({ name: "Mine", blocks: ["shell", "plan"] }));
  expect(blocks()).toBeUndefined();
});

it("counts no change for a block that cannot be on", () => {
  expect(mixOf("wright", ["plan", "mcp"], ["plan"], ["mcp"])).toBeNull();
  expect(mixOf("wright", ["plan"], ["web"])).toEqual({ work: "wright", blocks: ["web"], added: ["web"], removed: ["plan"] });
});

it("switches a preset it can call on off and on for one conversation", async () => {
  const main = { ...review, id: "main", name: "Main", blocks: ["plan", "agents"], works: ["review"] };
  vi.spyOn(api, "blocks").mockResolvedValue({ ...view, blocks: [...view.blocks, block("agents")] } as BlocksView);
  const onMix = vi.fn();
  const board = (blocks?: string[]) => <NewSessionBoard works={[main, review]} recent={[]}
    onPick={vi.fn()} onManage={vi.fn()} onMix={onMix}
    work={main} mix={blocks ? { work: "main", blocks, added: [], removed: [] } : null} projectId="p" model="" />;
  const { rerender } = render(board());
  const row = within(await screen.findByRole("group", { name: "Can call on" }));
  const helper = row.getByRole("button", { name: "Review" });
  expect(helper.getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(helper);
  expect(onMix).toHaveBeenLastCalledWith({ work: "main", blocks: ["plan", "agents"], added: [], removed: ["work:review"] });
  // It is started as a subagent, so that block comes and goes with it.
  fireEvent.click(screen.getByRole("button", { name: "Subagents" }));
  expect(onMix).toHaveBeenLastCalledWith(expect.objectContaining({ blocks: ["plan"], removed: ["agents", "work:review"] }));
  rerender(board(["plan"]));
  fireEvent.click(helper);
  expect(onMix).toHaveBeenLastCalledWith(null);
});

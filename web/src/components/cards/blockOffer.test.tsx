import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import { WorksContext } from "../../app/useWorks";
import type { BlockMark, BlocksView, TimelineItem, Work } from "../../types";
import { blockHistory, OfferContext, openOffer, suggestedBlocks, type OfferActions } from "../timeline/offer";
import { BlockOffer, BlockQuestion } from "./BlockOffer";
import { SessionBlockDrawer } from "./SessionBlockDrawer";

const view = {
  on: ["knowledge"], preset: "", presets: {}, basic: { tokens: 1, prompt_tokens: 1, tools: [] },
  lookup: { tokens: 0, blocks: [] },
  blocks: ["knowledge", "edit"].map((id) => ({
    id, group: "code", tokens: 100, prompt_tokens: 0, tools: [], switch: "", needs: "" as const,
  })),
} satisfies BlocksView;
const work = { id: "letters", name: "Letters", blocks: ["knowledge"] } as unknown as Work;
const save = vi.fn(async () => true);

function show(sessionId: string, actions: Partial<OfferActions> = {}) {
  return render(<WorksContext value={{ find: (id) => id === work.id ? work : undefined, save }}>
    <OfferContext value={{ open: "c1", running: false, work: "letters", ...actions }}>
      <BlockOffer ids={["edit"]} sessionId={sessionId} callId="c1" />
    </OfferContext>
  </WorksContext>);
}

beforeEach(() => {
  vi.spyOn(api, "sessionBlocks").mockResolvedValue(view);
  vi.spyOn(api, "setSessionBlocks").mockImplementation(async (_, on) => ({ ...view, on: on ?? [], own: true }));
  vi.spyOn(api, "submitTurn").mockResolvedValue({});
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); save.mockClear(); });

it("reads the blocks a call names", () => {
  expect(suggestedBlocks("suggest_blocks", { blocks: ["edit", "edit", 3] })).toEqual(["edit"]);
  expect(suggestedBlocks("read", { blocks: ["edit"] })).toBeNull();
});

it("puts the block on for this conversation and goes on", async () => {
  show("s1");
  fireEvent.click(await screen.findByRole("button", { name: "Add and go on" }));
  await screen.findByRole("status");
  expect(api.setSessionBlocks).toHaveBeenCalledWith("s1", ["knowledge", "edit"]);
  expect(api.submitTurn).toHaveBeenCalledExactlyOnceWith("s1", expect.objectContaining({
    prompt: "I added: Change files. Go on.",
  }));
  expect(save).not.toHaveBeenCalled();
});

it("keeps the blocks that are chosen but not set up yet", async () => {
  vi.mocked(api.sessionBlocks).mockResolvedValue({ ...view, chosen: ["knowledge", "images"] });
  show("s1");
  fireEvent.click(await screen.findByRole("button", { name: "Add and go on" }));
  await waitFor(() => expect(api.setSessionBlocks).toHaveBeenCalledWith("s1", ["knowledge", "images", "edit"]));
});

it("puts it into the work for good, which a trial always does", async () => {
  const { unmount } = show("s1");
  fireEvent.click(await screen.findByRole("button", { name: /Letters/ }));
  await waitFor(() => expect(api.submitTurn).toHaveBeenCalledOnce());
  expect(save).toHaveBeenCalledExactlyOnceWith("letters", { blocks: ["knowledge", "edit"] });
  unmount();

  show("trial-1");
  fireEvent.click(await screen.findByRole("button", { name: "Add and go on" }));
  await waitFor(() => expect(api.submitTurn).toHaveBeenCalledTimes(2));
  expect(save).toHaveBeenCalledTimes(2);
  expect(api.setSessionBlocks).not.toHaveBeenCalled();
});

it("does not go on when the work could not be saved", async () => {
  save.mockResolvedValueOnce(false);
  show("trial-1");
  const button = await screen.findByRole("button", { name: "Add and go on" });
  fireEvent.click(button);
  await waitFor(() => expect(button).toHaveProperty("disabled", false));
  expect(api.submitTurn).not.toHaveBeenCalled();
});

it("opens a conversation that is closed first", async () => {
  vi.mocked(api.sessionBlocks).mockRejectedValueOnce(new Error("closed"));
  const wake = vi.fn(async (id: string) => id);
  show("s1", { wake });
  fireEvent.click(screen.getByRole("button", { name: "Add and go on" }));
  await waitFor(() => expect(api.submitTurn).toHaveBeenCalledOnce());
  expect(wake).toHaveBeenCalledExactlyOnceWith("s1");
  expect(api.setSessionBlocks).toHaveBeenCalledWith("s1", ["knowledge", "edit"]);
});

it("waits for the turn to end, and is over once something else was asked", () => {
  const { unmount } = show("s1", { running: true });
  expect(screen.getByRole("button", { name: "Add and go on" })).toHaveProperty("disabled", true);
  unmount();
  show("s1", { open: undefined });
  expect(screen.queryByRole("button")).toBeNull();

  const call = { id: "t1", kind: "tool" as const, name: "suggest_blocks", call_id: "c1" };
  const user = (id: string) => ({ id, kind: "text" as const, role: "user" });
  expect(openOffer({ timeline: [user("u1"), call], active_turn: null })).toBe("c1");
  expect(openOffer({ timeline: [user("u1"), call, user("u2")], active_turn: null })).toBeUndefined();
});

const asks = (call: string, ...blocks: string[]): TimelineItem => ({
  id: call, kind: "tool", name: "suggest_blocks", call_id: call, phase: "succeeded", arguments: { blocks },
});
const says = (id: string, blocks?: BlockMark): TimelineItem => ({ id, kind: "text", role: "user", text: id, blocks });

it("tells what became of each suggestion at the time, whatever is on now", () => {
  const { answers, taken, changes } = blockHistory([
    says("m1", { on: ["read"] }), asks("c1", "web"),
    says("m2", { on: ["read", "web"], added: ["web"], said: true }), asks("c2", "edit"),
    says("m3"), says("m4", { on: ["read", "plan"], added: ["plan"], removed: ["web"] }), asks("c3", "web"),
    // Put on by hand and then asked something else: nobody answered the suggestion.
    says("m5", { on: ["read", "plan", "web"], added: ["web"] }),
  ]);
  expect([...answers]).toEqual([["c1", ["web"]], ["c2", []], ["c3", ["web"]]]);
  expect([...taken]).toEqual([["m2", ["web"]]]);
  expect([...changes.keys()]).toEqual(["m4", "m5"]);
});

it("says nothing of a suggestion from before the blocks were kept", () => {
  expect(blockHistory([says("m1"), asks("c1", "web"), says("m2")]).answers.size).toBe(0);
});

it("stays as what was suggested, and says so when it was not added", () => {
  const { unmount } = show("s1", { open: undefined, answers: new Map([["c1", ["edit"]]]) });
  expect(document.querySelector(".block-offered")?.textContent).toContain("Suggested block Change files");
  expect(screen.queryByRole("status")).toBeNull();
  expect(screen.queryByRole("button")).toBeNull();
  unmount();
  show("s1", { open: undefined, answers: new Map([["c1", []]]) });
  expect(screen.getByRole("status").textContent).toBe("Not added");
  expect(screen.queryByRole("button")).toBeNull();
});

function ask(sessionId: string, respond = vi.fn(async () => true)) {
  render(<WorksContext value={{ find: (id) => id === work.id ? work : undefined, save }}>
    <OfferContext value={{ running: true, work: "letters" }}>
      <BlockQuestion sessionId={sessionId} respond={respond}
        interaction={{ request_id: "q1", kind: "ask_user", call_id: "c1", blocks: ["edit"], options: ["add", "skip"] }} />
    </OfferContext>
  </WorksContext>);
  return respond;
}

it("answers the waiting turn, which goes on by itself", async () => {
  const respond = ask("s1");
  fireEvent.click(screen.getByRole("button", { name: "Add" }));
  await waitFor(() => expect(respond).toHaveBeenCalledExactlyOnceWith("q1", "add"));
  cleanup();
  const refused = ask("s1");
  fireEvent.click(screen.getByRole("button", { name: "Don’t add" }));
  await waitFor(() => expect(refused).toHaveBeenCalledExactlyOnceWith("q1", "skip"));
  expect(save).not.toHaveBeenCalled();
  expect(api.setSessionBlocks).not.toHaveBeenCalled();
  expect(api.submitTurn).not.toHaveBeenCalled();
});

it("puts it into the preset before it answers, and does not answer when that failed", async () => {
  const respond = ask("s1");
  fireEvent.click(screen.getByRole("button", { name: /Letters/ }));
  await waitFor(() => expect(respond).toHaveBeenCalledExactlyOnceWith("q1", "add"));
  expect(save).toHaveBeenCalledExactlyOnceWith("letters", { blocks: ["knowledge", "edit"] });
  cleanup();
  save.mockResolvedValueOnce(false);
  const failed = ask("trial-1");
  const button = screen.getByRole("button", { name: "Add" });
  fireEvent.click(button);
  await waitFor(() => expect(save).toHaveBeenCalledTimes(2));
  await waitFor(() => expect(button).toHaveProperty("disabled", false));
  expect(failed).not.toHaveBeenCalled();
});

it("records what was decided, which nobody has to answer any more", () => {
  const decided = (call: string, ...added: string[]) => ({ ...asks(call, "web"), result: { ok: true, data: { added } } }) as TimelineItem;
  const { changes, answers } = blockHistory([
    says("m1", { on: ["read"] }), decided("c1", "web"),
    says("m2", { on: ["read", "web", "plan"], added: ["plan"] }), decided("c2"), says("m3"),
  ]);
  expect(answers.size).toBe(0);
  expect([...changes.keys()]).toEqual(["m2"]);
  expect(openOffer({ timeline: [says("m1"), decided("c1", "web")], active_turn: null })).toBeUndefined();

  render(<BlockOffer ids={["edit"]} callId="c1" data={{ added: ["edit"] }} />);
  // It is their answer, so it stands where their messages do.
  const said = () => document.querySelector(".user-msg")?.textContent;
  expect(said()).toBe("AddedChange files");
  cleanup();
  render(<BlockOffer ids={["edit"]} callId="c1" data={{ added: [], answer: "Just tell me" }} />);
  expect(said()).toBe("Not addedChange filesJust tell me");
  expect(screen.queryByRole("button")).toBeNull();
});

it("opens what a block is, with whether this conversation has it", async () => {
  const shown = vi.fn();
  render(<OfferContext value={{ running: false, show: shown }}><BlockOffer ids={["edit"]} callId="c1" data={{ added: ["edit"] }} />
  </OfferContext>);
  const [chip] = screen.getAllByRole("button", { name: "Change files" });
  expect(chip.dataset.group).toBe("code");
  fireEvent.click(chip);
  expect(shown).toHaveBeenCalledExactlyOnceWith("edit");
  cleanup();

  const onChange = vi.fn();
  const onClose = vi.fn();
  const drawer = <SessionBlockDrawer id="edit" sessionId="s1" projectId={null} onChange={onChange} onClose={onClose} />;
  render(drawer);
  expect(await screen.findByText("Not on in this conversation")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Change its blocks" }));
  expect(onClose).toHaveBeenCalledOnce();
  expect(onChange).toHaveBeenCalledOnce();
  cleanup();
  // Looking something up does not open a conversation that is closed.
  vi.mocked(api.sessionBlocks).mockRejectedValueOnce(new Error("closed"));
  const general = vi.spyOn(api, "blocks").mockResolvedValue(view);
  render(drawer);
  expect(await screen.findByText("100 tokens")).toBeTruthy();
  expect(general).toHaveBeenCalledOnce();
  expect(screen.queryByText(/in this conversation/)).toBeNull();
});

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import { WorksContext } from "../../app/useWorks";
import type { BlocksView, Work } from "../../types";
import { OfferContext, openOffer, type OfferActions } from "../timeline/offer";
import { BlockOffer, suggestedBlocks } from "./BlockOffer";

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
  fireEvent.click(await screen.findByRole("button", { name: "Put it on and go on" }));
  await screen.findByRole("status");
  expect(api.setSessionBlocks).toHaveBeenCalledWith("s1", ["knowledge", "edit"]);
  expect(api.submitTurn).toHaveBeenCalledExactlyOnceWith("s1", expect.objectContaining({
    prompt: "I put on: Change files. Go on.",
  }));
  expect(save).not.toHaveBeenCalled();
});

it("puts it into the work for good, which a trial always does", async () => {
  const { unmount } = show("s1");
  fireEvent.click(await screen.findByRole("button", { name: /Letters/ }));
  await waitFor(() => expect(api.submitTurn).toHaveBeenCalledOnce());
  expect(save).toHaveBeenCalledExactlyOnceWith("letters", { blocks: ["knowledge", "edit"] });
  unmount();

  show("trial-1");
  fireEvent.click(await screen.findByRole("button", { name: "Put it on and go on" }));
  await waitFor(() => expect(api.submitTurn).toHaveBeenCalledTimes(2));
  expect(save).toHaveBeenCalledTimes(2);
  expect(api.setSessionBlocks).not.toHaveBeenCalled();
});

it("does not go on when the work could not be saved", async () => {
  save.mockResolvedValueOnce(false);
  show("trial-1");
  const button = await screen.findByRole("button", { name: "Put it on and go on" });
  fireEvent.click(button);
  await waitFor(() => expect(button).toHaveProperty("disabled", false));
  expect(api.submitTurn).not.toHaveBeenCalled();
});

it("opens a conversation that is closed first", async () => {
  vi.mocked(api.sessionBlocks).mockRejectedValueOnce(new Error("closed"));
  const wake = vi.fn(async (id: string) => id);
  show("s1", { wake });
  fireEvent.click(screen.getByRole("button", { name: "Put it on and go on" }));
  await waitFor(() => expect(api.submitTurn).toHaveBeenCalledOnce());
  expect(wake).toHaveBeenCalledExactlyOnceWith("s1");
  expect(api.setSessionBlocks).toHaveBeenCalledWith("s1", ["knowledge", "edit"]);
});

it("waits for the turn to end, and is over once something else was asked", () => {
  const { unmount } = show("s1", { running: true });
  expect(screen.getByRole("button", { name: "Put it on and go on" })).toHaveProperty("disabled", true);
  unmount();
  show("s1", { open: undefined });
  expect(screen.queryByRole("button")).toBeNull();

  const call = { id: "t1", kind: "tool" as const, name: "suggest_blocks", call_id: "c1" };
  const user = (id: string) => ({ id, kind: "text" as const, role: "user" });
  expect(openOffer({ timeline: [user("u1"), call], active_turn: null })).toBe("c1");
  expect(openOffer({ timeline: [user("u1"), call, user("u2")], active_turn: null })).toBeUndefined();
});

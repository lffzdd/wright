// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../api";
import { DialogHost } from "../components/ui/dialogs";
import type { BlocksView, Work } from "../types";
import { NEW_WORK } from "./useWorkEditor";
import { useWorks } from "./useWorks";

const review: Work = {
  id: "review", name: "Review", description: "", icon: "review", color: "orange", instructions: "Be strict.",
  instruction_tokens: 3, model: "", effort: "", blocks: ["plan"], works: [], knowledge: [], servers: [], skills: [],
  mention_tokens: 5, starters: [], builtin: false, changed: false,
};

beforeEach(() => {
  vi.spyOn(api, "works").mockResolvedValue({ works: [review] });
  vi.spyOn(api, "previewWork").mockResolvedValue(review);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

async function open(id: string) {
  const onError = vi.fn();
  render(<DialogHost />);
  const { result } = renderHook(() => useWorks(true, onError, () => "p"));
  await waitFor(() => expect(result.current.works).toHaveLength(2));
  act(() => result.current.editor.show(id));
  return { result, onError };
}

it("saves nothing before it is asked to, and then only what is different", async () => {
  const save = vi.spyOn(api, "saveWork").mockImplementation(async (_, values) => ({ ...review, ...values }));
  const { result } = await open("review");
  act(() => { result.current.editor.change("review", { instructions: "Be kind.", blocks: ["plan"] }); });
  expect(result.current.editor.work.instructions).toBe("Be kind.");
  expect(result.current.find("review")?.instructions).toBe("Be strict.");
  expect(result.current.editor.unsaved).toEqual({ instructions: "Be kind." });
  expect(save).not.toHaveBeenCalled();
  await act(async () => { await result.current.editor.store(); });
  expect(save).toHaveBeenCalledExactlyOnceWith("review", { instructions: "Be kind." });
  expect(result.current.editor.dirty).toBe(false);
  expect(result.current.find("review")?.instructions).toBe("Be kind.");
});

it("leaves no trace of a new one that nobody touched, and creates one when asked", async () => {
  const create = vi.spyOn(api, "newWork").mockImplementation(async (values) => ({ ...review, ...values, id: "mine" }));
  const { result } = await open(NEW_WORK);
  await act(async () => { expect(await result.current.editor.leave()).toBe(true); });
  expect(create).not.toHaveBeenCalled();
  act(() => { result.current.editor.change(NEW_WORK, { name: "Mine", blocks: ["read"] }); });
  const { visit } = result.current.editor;
  await act(async () => { await result.current.editor.store(); });
  expect(create).toHaveBeenCalledExactlyOnceWith({ name: "Mine", blocks: ["read"] });
  // The same visit, so the conversation beside it goes on.
  expect(result.current.editor).toMatchObject({ id: "mine", isNew: false, dirty: false, visit });
});

it("weighs a new one that has no name yet", async () => {
  const { result } = await open(NEW_WORK);
  act(() => { result.current.editor.change(NEW_WORK, { instructions: "Be kind." }); });
  await waitFor(() => expect(result.current.editor.work.instruction_tokens).toBe(3));
  expect(api.previewWork).toHaveBeenCalledExactlyOnceWith(NEW_WORK, { name: "Untitled preset", instructions: "Be kind." });
});

it("asks about changes on the way out: stay, drop or save", async () => {
  const save = vi.spyOn(api, "saveWork").mockResolvedValue({ ...review, name: "Strict" });
  const { result } = await open("review");
  const answer = async (button: string) => {
    act(() => { result.current.editor.change("review", { name: "Strict" }); });
    let gone: Promise<boolean> = Promise.resolve(false);
    act(() => { gone = result.current.editor.leave(); });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: button })); await gone; });
    return gone;
  };
  expect(await answer("Keep editing")).toBe(false);
  expect(result.current.editor.dirty).toBe(true);
  expect(await answer("Don’t save")).toBe(true);
  expect(result.current.editor.work.name).toBe("Review");
  expect(save).not.toHaveBeenCalled();
  expect(await answer("Save")).toBe(true);
  expect(save).toHaveBeenCalledOnce();
});

it("keeps the changes when they cannot be saved", async () => {
  vi.spyOn(api, "saveWork").mockRejectedValue(new Error("disk full"));
  const { result, onError } = await open("review");
  act(() => { result.current.editor.change("review", { name: "Strict" }); });
  await act(async () => { expect(await result.current.editor.store()).toBeNull(); });
  expect(onError).toHaveBeenCalledOnce();
  expect(result.current.editor.work.name).toBe("Strict");
});

it("keeps the instructions of the default with the works, and its blocks in the settings", async () => {
  const ready: Work = { ...review, id: "wright", name: "Wright", builtin: true, blocks: null, instructions: "Run the tests.", ready_instructions: "Run the tests." };
  vi.spyOn(api, "works").mockResolvedValue({ works: [review], default: ready });
  const save = vi.spyOn(api, "saveWork").mockImplementation(async (_, values) => ({ ...ready, ...values, changed: true }));
  const chooseBlocks = vi.spyOn(api, "chooseBlocks").mockResolvedValue({} as BlocksView);
  const { result } = await open("wright");
  expect(result.current.editor.work.instructions).toBe("Run the tests.");

  act(() => { result.current.editor.change("wright", { instructions: "Answer in rhymes." }); });
  await act(async () => { await result.current.editor.store(); });
  expect(save).toHaveBeenCalledExactlyOnceWith("wright", { instructions: "Answer in rhymes." });
  // Settings that nobody touched stay as they are.
  expect(chooseBlocks).not.toHaveBeenCalled();
  expect(result.current.find("wright")).toMatchObject({ instructions: "Answer in rhymes.", changed: true });
  expect(result.current.works).toHaveLength(2);

  act(() => { result.current.editor.change("wright", { blocks: ["read"] }); });
  await act(async () => { await result.current.editor.store(); });
  expect(chooseBlocks).toHaveBeenCalledExactlyOnceWith(null, "user", ["read"]);
  expect(save).toHaveBeenCalledOnce();
});

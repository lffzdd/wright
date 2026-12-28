import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../api";
import type { SideSummary } from "../types";
import { useSideChats } from "./useSideChats";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("does not bring back a deleted side chat when an older list arrives late", async () => {
  const side = { session_id: "s-side-1", execution: "idle", title: "One" } as SideSummary;
  const answers: Array<(value: { sides: SideSummary[] }) => void> = [];
  vi.spyOn(api, "sides").mockImplementation(() => new Promise((resolve) => { answers.push(resolve); }));
  vi.spyOn(api, "deleteSide").mockResolvedValue({ deleted: true });
  const given = { mainId: "s", drafts: { updateDraft: vi.fn() }, onError: vi.fn() };
  const { result } = renderHook(() => useSideChats(given as unknown as Parameters<typeof useSideChats>[0]));
  await act(async () => { answers[0]({ sides: [side] }); });
  expect(result.current.sides).toEqual([side]);

  act(() => { void result.current.load(); });
  act(() => { result.current.remove(side.session_id); });
  await waitFor(() => expect(answers).toHaveLength(3));
  await act(async () => { answers[2]({ sides: [] }); });
  await act(async () => { answers[1]({ sides: [side] }); });
  expect(result.current.sides).toEqual([]);
});

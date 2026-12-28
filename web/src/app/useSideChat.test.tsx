import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../api";
import { emptyDraft } from "../components/composer/draft";
import type { Snapshot } from "../types";
import { useSideChat } from "./useSideChat";
import type { SideChats } from "./useSideChats";

class QuietSocket {
  static OPEN = 1;
  readyState = 0;
  close() { /* nothing to close */ }
  send() { /* never open */ }
}
const SIDE = "s-side-00000001";
const snapshot = (active: boolean) => ({
  session: { session_id: SIDE, active, status: "idle", execution_root: "/p" }, timeline: [], plan: {}, usage: {},
  pending_interactions: [], seq: 0,
}) as unknown as Snapshot;
const chats = {
  mainId: "s", live: false, drafts: { draftFor: () => emptyDraft(), draftsRef: { current: {} }, updateDraft: vi.fn() },
  toMain: vi.fn(), load: vi.fn(async () => undefined), onFilesChanged: vi.fn(),
} as unknown as SideChats;

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it("shows a side chat of a saved session without starting it, and starts it to ask", async () => {
  vi.stubGlobal("WebSocket", QuietSocket);
  const preview = vi.spyOn(api, "preview").mockResolvedValue(snapshot(false));
  vi.spyOn(api, "snapshot").mockResolvedValue(snapshot(true));
  const order: string[] = [];
  const open = vi.spyOn(api, "openSide").mockImplementation(async () => {
    order.push("open");
    return undefined as unknown as Awaited<ReturnType<typeof api.openSide>>;
  });
  const submit = vi.spyOn(api, "submitTurn").mockImplementation(async () => {
    order.push("submit");
    return {} as Awaited<ReturnType<typeof api.submitTurn>>;
  });
  const { result } = renderHook(() => useSideChat(SIDE, chats));
  act(() => result.current.open());
  await waitFor(() => expect(result.current.state).not.toBeNull());
  expect(preview).toHaveBeenCalled();
  expect(result.current.preview).toBe(true);
  expect(open).not.toHaveBeenCalled();

  await act(async () => { expect(await result.current.submit("c1", "Why?", [])).toBe("accepted"); });
  expect(order).toEqual(["open", "submit"]);
  expect(submit).toHaveBeenCalledWith(SIDE, expect.objectContaining({ command_id: "c1", prompt: "Why?" }));
  await waitFor(() => expect(result.current.preview).toBe(false));
});

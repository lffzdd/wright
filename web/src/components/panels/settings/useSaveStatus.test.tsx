import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useSaveStatus } from "./useRuntimeSettings";

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); });

it("leaves no timer behind when Settings close before a save ends", async () => {
  const { result, unmount } = renderHook(() => useSaveStatus());
  let saved: () => void = () => {};
  const work = new Promise<void>((resolve) => { saved = resolve; });
  let running: Promise<unknown> = Promise.resolve();
  act(() => { running = result.current.run(() => work); });
  unmount();
  saved();
  await running;
  expect(vi.getTimerCount()).toBe(0);
});

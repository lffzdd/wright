// @vitest-environment jsdom
import { renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { useInTurn } from "./useInTurn";

it("starts a change once the one before has ended, also when that failed", async () => {
  const { result } = renderHook(() => useInTurn());
  let fail: (reason: Error) => void = () => undefined;
  const first = result.current(() => new Promise<string>((_, reject) => { fail = reject; }));
  const change = vi.fn(async () => "saved");
  const second = result.current(change);
  await Promise.resolve();
  expect(change).not.toHaveBeenCalled();
  fail(new Error("offline"));
  await expect(first).rejects.toThrow("offline");
  await expect(second).resolves.toBe("saved");
});

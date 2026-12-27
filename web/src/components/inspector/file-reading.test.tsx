import { act, cleanup, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setLocale } from "../../i18n";
import { FileCode } from "./FileCode";
import { useFileContent } from "./useFileContent";

beforeEach(() => setLocale("en"));
afterEach(() => { cleanup(); vi.useRealTimers(); });

it("comes back by itself after a file could not be read", async () => {
  vi.useFakeTimers();
  const read = vi.fn().mockResolvedValueOnce({ content: "one", version: "1" })
    .mockRejectedValueOnce(new Error("gone")).mockResolvedValue({ content: "two", version: "2" });
  const { result } = renderHook(() => useFileContent("a.txt", true, read));
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
  expect(result.current.text).toBe("one");
  await act(async () => { await vi.advanceTimersByTimeAsync(2_000); });
  expect(result.current.error).toBe("gone");
  await act(async () => { await vi.advanceTimersByTimeAsync(2_000); });
  expect(result.current).toMatchObject({ text: "two" });
  expect(result.current.error).toBeUndefined();
});

it("does not read a file without a version over and over", async () => {
  vi.useFakeTimers();
  const read = vi.fn().mockResolvedValue({ content: "one" });
  renderHook(() => useFileContent("a.txt", true, read));
  await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
  expect(read).toHaveBeenCalledTimes(1);
});

it("starts the next part of a long file at its top", () => {
  const text = Array.from({ length: 9_000 }, (_, index) => `line ${index + 1}`).join("\n");
  const { container } = render(<FileCode path="a.txt" text={text} wrap={false} />);
  const box = () => container.querySelector<HTMLElement>(".file-view-code")!;
  box().scrollTop = 500;
  fireEvent.click(screen.getByRole("button", { name: "Later lines" }));
  expect(box().scrollTop).toBe(0);
});

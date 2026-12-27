import { act, cleanup, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { OwnCommand } from "../components/timeline/OwnCommand";
import { CommandMeta } from "../components/terminal/AgentCommands";
import { useCopyFeedback } from "./useCopyFeedback";

afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });

describe("useCopyFeedback", () => {
  it("reports copied state and resets after timeout", async () => {
    vi.useFakeTimers();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    const { result } = renderHook(() => useCopyFeedback(1000));
    expect(result.current.copied).toBe(false);
    await act(async () => { await result.current.copy("hello"); });
    expect(writeText).toHaveBeenCalledWith("hello");
    expect(result.current.copied).toBe(true);
    act(() => { vi.advanceTimersByTime(1000); });
    expect(result.current.copied).toBe(false);
  });

  it("shows visual confirmation after copying in OwnCommand and AgentCommands", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    render(<>
      <OwnCommand item={{ id: "c1", kind: "command", command: "ls", output: "README.md", status: "completed", exit_code: 0 }} />
      <CommandMeta call={{ callId: "s1", command: "pytest -q", phase: "succeeded", code: 0, output: "ok", durationMs: 50, refused: false, backgroundId: null }} />
    </>);
    const ownBtn = screen.getByRole("button", { name: "Copy output" });
    await act(async () => { fireEvent.click(ownBtn); });
    expect(ownBtn.getAttribute("aria-label")).toBe("Copied");
    const cmdBtn = screen.getByRole("button", { name: "Copy command" });
    await act(async () => { fireEvent.click(cmdBtn); });
    expect(cmdBtn.getAttribute("aria-label")).toBe("Copied");
  });
});

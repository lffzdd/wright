import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { openCommand, signedOutText } from "../app/signedOut";
import { StartFailed } from "./StartFailed";

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

it("names the port only where it is not the usual one", () => {
  expect(openCommand("9744")).toBe("wright open");
  expect(openCommand("8792")).toBe("wright open 8792");
});

it("offers the command and loads again once this browser is signed in", async () => {
  vi.useFakeTimers();
  const reload = vi.fn();
  let status = 401;
  vi.stubGlobal("location", { port: "8792", reload, href: "http://127.0.0.1:8792/" });
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", {
    status, headers: { "Content-Type": "application/json" },
  })));
  const writeText = vi.fn(async () => undefined);
  vi.stubGlobal("navigator", { clipboard: { writeText } });

  render(<StartFailed reason={signedOutText()} />);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: /wright open 8792/ })); });
  expect(writeText).toHaveBeenCalledWith("wright open 8792");
  await act(async () => { await vi.advanceTimersByTimeAsync(2500); });
  expect(reload).not.toHaveBeenCalled();
  status = 200;
  await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
  expect(reload).toHaveBeenCalled();
});

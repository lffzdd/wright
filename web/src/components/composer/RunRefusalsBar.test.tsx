import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { RunRefusal } from "../../types";
import { noRuns } from "../works/testRuns";
import { RunRefusalsBar } from "./RunRefusalsBar";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const site: RunRefusal = { id: "a", kind: "site", target: "example.com:443", why: "", allowed: false };
const push: RunRefusal = { id: "b", kind: "command", target: "git push", why: "each_time", allowed: false };

const newest = (id: string, status: string, refused = 0) => ({
  ...noRuns(), open: vi.fn(async () => undefined), schedules: [{
  id: "job", name: "daily", work: "w", news: null, run: { id, status, error: "", at: 1, openable: true, refused, question: "" },
}] });

function show(items: RunRefusal[], runs = newest("run_1", "completed", 1), runId = "run_1") {
  const read = vi.spyOn(api, "runRefusals").mockResolvedValue({ schedule: "job", items });
  const onError = vi.fn();
  const bar = (now: typeof runs) => <RunRefusalsBar runId={runId} projectId="p" runs={now} onError={onError} />;
  const { container, rerender } = render(bar(runs));
  return { read, onError, container, later: (now: typeof runs) => rerender(bar(now)) };
}

describe("RunRefusalsBar", () => {
  it("allows one thing, only on a click, and offers nothing that cannot be allowed", async () => {
    const allow = vi.spyOn(api, "allowRefused")
      .mockResolvedValue({ schedule: "job", items: [{ ...site, allowed: true }, push] });
    show([site, push]);
    expect(await screen.findByText("Needs your approval each time")).toBeTruthy();
    expect(allow).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /^Allow/ }));
    expect(await screen.findByText("Allowed")).toBeTruthy();
    expect(allow).toHaveBeenCalledExactlyOnceWith("p", "run_1", "a");
    expect(screen.queryByRole("button", { name: /^Allow/ })).toBeNull();
  });

  it("runs the schedule again and leads to that run once it ended", async () => {
    const act = vi.spyOn(api, "scheduleAction").mockResolvedValue({ id: "run_2" });
    const { later } = show([{ ...site, allowed: true }]);
    fireEvent.click(await screen.findByRole("button", { name: "Run again" }));
    await waitFor(() => expect(act).toHaveBeenCalledWith("p", "job", "run"));
    expect((await screen.findByRole("button", { name: /Running again/ })).hasAttribute("disabled")).toBe(true);
    later(newest("run_2", "running"));
    expect(screen.queryByRole("button", { name: "Open the newest run" })).toBeNull();
    const ended = newest("run_2", "completed");
    later(ended);
    fireEvent.click(screen.getByRole("button", { name: "Open the newest run" }));
    expect(ended.open).toHaveBeenCalledWith("w", { run_id: "run_2", openable: true });
  });

  it("is not there when the schedule went well since, nor for an ordinary conversation", async () => {
    const { read, container } = show([{ ...site, allowed: true }], newest("run_2", "completed"));
    await waitFor(() => expect(read).toHaveBeenCalled());
    await Promise.resolve();
    expect(container.innerHTML).toBe("");
    cleanup();
    read.mockClear();
    show([site], undefined, "ab12cd");
    expect(read).not.toHaveBeenCalled();
  });

  it("says when it could not be saved, and leaves it to be tried again", async () => {
    vi.spyOn(api, "allowRefused").mockRejectedValue(new Error("no"));
    const { onError } = show([site]);
    fireEvent.click(await screen.findByRole("button", { name: /^Allow/ }));
    await waitFor(() => expect(onError).toHaveBeenCalled());
    expect(screen.getByRole("button", { name: /^Allow/ }).hasAttribute("disabled")).toBe(false);
  });
});

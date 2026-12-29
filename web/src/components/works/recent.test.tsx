import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { SessionSummary, Work, WorksRecent } from "../../types";
import { UsageByWork } from "../panels/settings/UsageByWork";
import { recentRows } from "./recentRows";
import { useWorkRecent, WorkRecent } from "./WorkRecent";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const session = (id: string, extra: Partial<SessionSummary> = {}): SessionSummary => ({
  session_id: id, project_id: "p", status: "completed", user_goal: id, work: "review", active: false,
  talked_at: "2026-12-01T10:00:00Z", ...extra,
});
const schedule = (id: string, run: Partial<WorksRecent["schedules"][number]["run"]> = {}) => ({
  id, name: id, work: "review",
  run: { id: `${id}-run`, status: "completed", error: "", at: 1_000, openable: true, refused: 0, ...run },
});
const titles = (rows: ReturnType<typeof recentRows>) => rows.map((row) => row.title);

describe("what a work did last", () => {
  it("puts first what waits, then what went wrong by itself, then the newest", () => {
    const rows = recentRows("review", "p", [
      session("old", { talked_at: "2026-11-01T10:00:00Z" }), session("new"),
      session("asks", { pending_interactions: 1, talked_at: "2026-10-01T10:00:00Z" }),
    ], [schedule("broken", { status: "failed", error: "no connection" }), schedule("fine")]);
    expect(titles(rows)).toEqual(["asks", "broken", "new", "old"]);
    expect(rows[1]).toMatchObject({ label: "web.work.recent_failed", reason: "no connection" });
  });

  it("leaves out other works, other projects, and a run that is a conversation now", () => {
    const rows = recentRows("review", "p", [
      session("mine"), session("other", { work: "ask" }), session("default", { work: "" }),
      session("elsewhere", { project_id: "q" }), session("weekly-run"),
    ], [schedule("weekly", { status: "failed" })]);
    expect(titles(rows)).toEqual(["mine", "weekly-run"]);
    expect(titles(recentRows("wright", "p", [session("default", { work: "" })], []))).toEqual(["default"]);
  });

  it("opens the conversation, the run, or the workbench when nothing was kept", async () => {
    const work = { id: "review" } as Work;
    vi.spyOn(api, "worksRecent").mockResolvedValue({ tokens: { review: 1_500 }, schedules: [
      schedule("weekly", { refused: 2 }), schedule("lost", { status: "failed", error: "work unavailable", openable: false }),
    ] });
    const openRun = vi.spyOn(api, "openRun").mockResolvedValue({ session_id: "s" });
    const openSession = vi.fn(async () => undefined);
    const onEdit = vi.fn();
    const sessions = [session("talk")];
    function Front() {
      return <WorkRecent {...useWorkRecent(work, "p", sessions)} projectId="p" openSession={openSession}
        onEdit={onEdit} onError={vi.fn()} />;
    }
    render(<Front />);
    expect(await screen.findByText("1.5K tokens this month")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /talk/ }));
    expect(openSession).toHaveBeenLastCalledWith("talk");
    fireEvent.click(screen.getByRole("button", { name: /weekly.*2 refused/ }));
    await waitFor(() => expect(openSession).toHaveBeenLastCalledWith("s"));
    expect(openRun).toHaveBeenCalledExactlyOnceWith("p", "weekly-run");
    fireEvent.click(screen.getByRole("button", { name: /lost.*work unavailable/ }));
    expect(onEdit).toHaveBeenCalledOnce();
  });
});

describe("UsageByWork", () => {
  const row = (work: string, tokens: number) => ({
    work, requests: 1, tokens, input_tokens: tokens, cache_read_tokens: 0, output_tokens: 0,
  });

  it("names what no work asked for, and shows nothing before any was recorded with one", () => {
    const { container, rerender } = render(<UsageByWork rows={[row("", 7)]} />);
    expect(container.innerHTML).toBe("");
    rerender(<UsageByWork rows={[row("gone", 30), row("", 7)]} />);
    const [, gone, none] = screen.getAllByRole("row");
    expect(within(gone).getByText("Deleted (gone)")).toBeTruthy();
    expect(within(none).getByText("Requests without one")).toBeTruthy();
  });
});

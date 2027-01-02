import { RunSwitch } from "./RunSwitch";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import { useScheduledRuns, type ScheduledRuns } from "../../app/useScheduledRuns";
import type { BlocksView, RunNews, SessionSummary, Work, WorksRecent } from "../../types";
import { UsageByWork } from "../panels/settings/UsageByWork";
import { recentRows } from "./recentRows";
import { SessionWork } from "./SessionWork";
import { useWorkRecent, WorkRecent } from "./WorkRecent";
import { WorkNews } from "./WorkNews";

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers(); });

const session = (id: string, extra: Partial<SessionSummary> = {}): SessionSummary => ({
  session_id: id, project_id: "p", status: "completed", user_goal: id, work: "review", active: false,
  talked_at: "2026-12-01T10:00:00Z", ...extra,
});
const schedule = (id: string, run: Partial<WorksRecent["schedules"][number]["run"]> = {}) => ({
  id, name: id, work: "review",
  run: { id: `${id}-run`, status: "completed", error: "", at: 1_000, openable: true, refused: 0, question: "", ...run },
  news: null as RunNews | null,
});
const news = (kind: RunNews["kind"], extra: Partial<RunNews> = {}): RunNews => ({
  kind, run_id: `${kind}-run`, openable: true, error: "", refused: 0, count: 1, question: "", ...extra,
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

  it("puts a run that waits for an answer in front", () => {
    const rows = recentRows("review", "p", [session("new")], [schedule("letters", { question: "Where to?" })]);
    expect(rows[0]).toMatchObject({ title: "letters", label: "web.work.news_asks", reason: "Where to?", tone: "wait" });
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
    const answer = { tokens: { review: 1_500 }, schedules: [
      schedule("weekly", { refused: 2 }), schedule("lost", { status: "failed", error: "work unavailable", openable: false }),
    ] };
    const { openSession, onEdit } = show(answer, "front");
    expect(await screen.findByText("1.5K tokens this month")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /talk/ }));
    expect(openSession).toHaveBeenLastCalledWith("talk");
    fireEvent.click(screen.getByRole("button", { name: /weekly.*2 refused/ }));
    await waitFor(() => expect(openSession).toHaveBeenLastCalledWith("weekly-run"));
    fireEvent.click(screen.getByRole("button", { name: /lost.*work unavailable/ }));
    expect(onEdit).toHaveBeenCalledExactlyOnceWith("review");
  });
});

const review = { id: "review", name: "Review", icon: "review", color: "blue", starters: [] } as unknown as Work;
const talks = [session("talk")];

/** The sidebar or the front page of a work, with what the server answers; `ask` lets the next poll come. */
function show(answer: WorksRecent, where: "nav" | "front", notify = false, list: Parameters<typeof useScheduledRuns>[2] = false) {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const ask = vi.spyOn(api, "worksRecent").mockResolvedValue(answer);
  const seeRun = vi.spyOn(api, "seeRun").mockResolvedValue({ seen: true });
  const openSession = vi.fn(async () => undefined);
  const onEdit = vi.fn();
  const onError = vi.fn();
  function Front({ runs }: { runs: ScheduledRuns }) {
    const source = { sessions: talks, openSession, runs };
    return <WorkRecent {...useWorkRecent(review, "p", source)} work={review} source={source} onError={onError} />;
  }
  function App() {
    const runs = useScheduledRuns("p", notify, list, openSession, { onEdit }, onError);
    return where === "nav" ? <>
      <WorkNews runs={runs} onMore={vi.fn()} /><RunSwitch runs={runs} /></> : <Front runs={runs} />;
  }
  render(<App />);
  const next = async (later: WorksRecent) => {
    ask.mockResolvedValue(later);
    await act(() => vi.advanceTimersByTimeAsync(10_000));
  };
  return { seeRun, openSession, onEdit, next };
}
const told = (...found: Array<RunNews | null>): WorksRecent => ({
  tokens: {}, schedules: found.map((item, at) => ({ ...schedule(`job${at}`), news: item })),
});

describe("a scheduled run on screen", () => {
  const beside = {
    schedule: "job0", name: "Weekly", work: "review",
    runs: ["run_3", "run_2", "run_1"].map((id, at) => (
      { id, status: "completed", at: 1_000 - at, openable: true, refused: at === 1 ? 1 : 0, question: "" }
    )),
  };

  it("is in the sidebar only while it is read, and leads to the runs before and after it", async () => {
    vi.spyOn(api, "scheduledRun").mockResolvedValue(beside);
    const { seeRun, openSession } = show(told(null), "nav", false, { selected: "run_2", sessions: [] });
    expect((await screen.findByText("Weekly")).closest("[aria-current=page]")).toBeTruthy();
    expect(seeRun).toHaveBeenCalledWith("p", "run_2");
    fireEvent.click(screen.getByRole("button", { name: "Earlier run" }));
    expect(openSession).toHaveBeenLastCalledWith("run_1");
    fireEvent.click(screen.getByRole("button", { name: "Runs of Weekly" }));
    expect(screen.getByRole("menuitemradio", { name: /Refused/ }).getAttribute("aria-checked")).toBe("true");
    fireEvent.click(screen.getAllByRole("menuitemradio")[0]);
    expect(openSession).toHaveBeenLastCalledWith("run_3");
  });

  it("is a conversation in the list once it was continued", async () => {
    vi.spyOn(api, "scheduledRun").mockResolvedValue(beside);
    show(told(null), "nav", false, { selected: "run_3", sessions: [session("run_3")] });
    expect(await screen.findByRole("button", { name: "Runs of Weekly" })).toBeTruthy();
    expect(screen.queryByText("Weekly")).toBeNull();
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Later run" }).disabled).toBe(true);
  });
});

describe("what a work did by itself", () => {
  it("names a schedule that went wrong, and opens the run at once", async () => {
    const { seeRun, openSession } = show(told(news("failed", { error: "no connection", count: 3 })), "nav");
    fireEvent.click(await screen.findByRole("button", { name: /job0.*Failed ×3/ }));
    await waitFor(() => expect(openSession).toHaveBeenCalledWith("failed-run"));
    expect(seeRun).toHaveBeenCalledWith("p", "failed-run");
    expect(screen.queryByText("job0")).toBeNull();
  });

  it("is gone with one click without opening it, also before the server knows", async () => {
    const { seeRun, openSession, next } = show(told(news("refused", { refused: 1 })), "nav");
    fireEvent.click(await screen.findByRole("button", { name: "Got it: job0" }));
    expect(seeRun).toHaveBeenCalledWith("p", "refused-run");
    expect(openSession).not.toHaveBeenCalled();
    await next(told(news("refused", { refused: 1 })));
    expect(screen.queryByText("job0")).toBeNull();
  });

  it("names one that went well after those that did not, until the front page showed it", async () => {
    show(told(news("done"), news("failed")), "nav");
    await screen.findByText("job0");
    expect(screen.getAllByRole("button", { name: /New result|Failed/ }).map((item) => item.textContent))
      .toEqual(["job1Failed", "job0New result"]);
    cleanup();
    const { seeRun } = show(told(news("done"), news("failed")), "front");
    await screen.findByText("job0");
    // Marked as seen after it is drawn.
    await waitFor(() => expect(seeRun).toHaveBeenCalledExactlyOnceWith("p", "done-run"));
  });

  it("names three and counts the rest", async () => {
    show(told(...["a", "b", "c", "d"].map((id) => news("failed", { run_id: id }))), "nav");
    expect(await screen.findByText("1 more")).toBeTruthy();
    expect(screen.queryByText("job3")).toBeNull();
  });

  it("sends one notice when a schedule begins to go wrong, and none for what was there or went well", async () => {
    const sent = vi.fn();
    class Notice {
      static permission = "granted";
      onclick: (() => void) | null = null;
      constructor(title: string, options: { body: string }) { sent(title, options.body, this); }
    }
    vi.stubGlobal("Notification", Notice);
    const old = news("failed", { run_id: "old" });
    const { next, openSession } = show(told(old, null, null), "nav", true);
    await screen.findByText("job0");
    await next(told(old, news("done"), news("failed", { run_id: "new", error: "no key" })));
    await next(told(old, null, news("failed", { run_id: "newer", error: "no key", count: 2 })));
    expect(sent).toHaveBeenCalledOnce();
    const [title, body, notice] = sent.mock.calls[0];
    expect([title, body]).toEqual(["Failed: job2", "no key"]);
    act(() => { (notice as Notice).onclick?.(); });
    await waitFor(() => expect(openSession).toHaveBeenCalledWith("new"));
  });
});

describe("SessionWork", () => {
  it("opens the board of the conversation, and what is changed there is for this one only", async () => {
    const block = (id: string) => ({ id, group: "code", tokens: 10, prompt_tokens: 0, tools: [], switch: "", needs: "" });
    const view = (chosen: string[]) => ({
      blocks: [block("plan"), block("web")], on: chosen, chosen, usual: ["plan"], own: true,
      basic: { tokens: 5, prompt_tokens: 5, tools: [] }, lookup: { tokens: 0, blocks: [] },
    }) as unknown as BlocksView;
    vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
    // Closed, so it is opened first.
    const read = vi.spyOn(api, "sessionBlocks").mockRejectedValueOnce(new Error("closed")).mockResolvedValue(view(["plan"]));
    const put = vi.fn(async () => view(["plan", "web"]));
    const actions = { resumeSelected: vi.fn(async () => "s"), changeWork: vi.fn(async () => undefined), changeBlocks: put };
    const choices = { works: [review], recent: [], mix: null, onPick: vi.fn(), onMix: vi.fn(), onManage: vi.fn() };
    const whole = { ...review, blocks: ["plan"], works: [], knowledge: [], servers: [], skills: [] };
    const shown = (blocks: string[] | null) => <SessionWork session={{ session_id: "s", work: "review", blocks }}
      find={() => whole} choices={choices} actions={actions} onError={vi.fn()} />;
    const { rerender } = render(shown(null));
    const name = () => document.querySelector(".session-work")?.textContent;
    expect(name()).toBe("Review");
    rerender(shown([]));
    expect(name()).toBe("Review · no blocks");
    rerender(shown(["plan", "web"]));
    expect(name()).toBe("Review · blocks changed");
    fireEvent.click(screen.getByRole("button", { name: "Preset and blocks: Review" }));
    const web = await screen.findByRole("button", { name: "Web and search" });
    expect(actions.resumeSelected).toHaveBeenCalledOnce();
    expect(web.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(web);
    await waitFor(() => expect(web.getAttribute("aria-pressed")).toBe("true"));
    expect(put).toHaveBeenLastCalledWith("s", ["plan", "web"], []);
    fireEvent.click(screen.getByRole("button", { name: "Undo changes" }));
    await waitFor(() => expect(put).toHaveBeenLastCalledWith("s", null, []));
    fireEvent.click(screen.getAllByRole("button", { name: "Review" })[0]);
    await waitFor(() => expect(actions.changeWork).toHaveBeenCalledWith("s", "review"));
    expect(choices.onMix).not.toHaveBeenCalled();
    expect(read).toHaveBeenCalledTimes(3);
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

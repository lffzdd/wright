import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Inspector } from "../inspector/Inspector";
import type { ViewState } from "../../types";
import { SkillsPage } from "./SkillsPage";
import { SchedulesPage } from "./SchedulesPage";
import { SearchDialog } from "./SearchDialog";
import { SettingsPage } from "./SettingsPage";
import { openPanel } from "../../testing/inspectorPanel";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const view = (sessionId: string): ViewState => ({
  stream_id: "stream",
  last_seq: 0,
  session: { session_id: sessionId, status: "idle", active: true },
  history: [],
  active_turn: null,
  plan: {},
  pending_interactions: [],
  notices: [],
  queued_commands: [],
  queue_depth: 0,
  usage: {
    prompt_tokens: null, completion_tokens: null, total_tokens: null,
    request_prompt_tokens: null, request_completion_tokens: null, request_total_tokens: null,
    context_tokens: null, context_limit: null,
  },
  seen: [],
  connection: "connected",
});

describe("workspace panels", () => {
  it("drops old search responses after changing workspace and contains Escape inside search", async () => {
    let release: (value: unknown) => void = () => undefined;
    const pending = new Promise((resolve) => { release = resolve; });
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => pending })));
    const close = vi.fn();
    const escaped = vi.fn();
    const onWindowKey = (event: KeyboardEvent) => { if (event.key === "Escape") escaped(); };
    window.addEventListener("keydown", onWindowKey);
    const props = { sessionId: null, close, openFile: () => undefined };
    const { rerender } = render(<SearchDialog {...props} projectId="a" />);
    fireEvent.change(screen.getByRole("textbox", { name: /Search files/ }), { target: { value: "readme" } });
    fireEvent.keyDown(screen.getByRole("textbox", { name: /Search files/ }), { key: "Enter" });
    rerender(<SearchDialog {...props} projectId="b" />);
    release({ results: [{ kind: "file", path: "old-workspace.md" }] });
    await Promise.resolve(); await Promise.resolve();
    expect(screen.queryByText("old-workspace.md")).toBeNull();
    fireEvent.keyDown(screen.getByRole("textbox", { name: /Search files/ }), { key: "Escape" });
    expect(close).toHaveBeenCalledOnce();
    expect(escaped).not.toHaveBeenCalled();
    window.removeEventListener("keydown", onWindowKey);
  });

  it("opens a matching task from search results", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => ({ results: [{ kind: "task", session_id: "saved", title: "Fix inspector" }] }) })));
    const openSession = vi.fn();
    render(<SearchDialog sessionId={null} projectId="p" close={() => undefined} openFile={() => undefined} openSession={openSession} />);
    fireEvent.change(screen.getByRole("textbox", { name: /Search files/ }), { target: { value: "inspector" } });
    fireEvent.click(screen.getByRole("button", { name: "Search kind" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Tasks" }));
    fireEvent.keyDown(screen.getByRole("textbox", { name: /Search files/ }), { key: "Enter" });
    fireEvent.click(await screen.findByRole("button", { name: "Fix inspector" }));
    expect(openSession).toHaveBeenCalledWith("saved");
  });

  it("previews a workspace file before any session exists", async () => {
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => ({ ok: true, json: async () => String(input).includes("/file?") ? { path: "README.md", content: "Workspace file content", binary: false } : { results: [{ kind: "file", path: "README.md" }] } })));
    const openFile = vi.fn();
    render(<SearchDialog sessionId={null} projectId="p" close={() => undefined} openFile={openFile} previewFiles />);
    fireEvent.change(screen.getByRole("textbox", { name: /Search files/ }), { target: { value: "readme" } });
    fireEvent.keyDown(screen.getByRole("textbox", { name: /Search files/ }), { key: "Enter" });
    fireEvent.click(await screen.findByRole("button", { name: "README.md" }));
    expect(await screen.findByText("Workspace file content")).toBeTruthy();
    expect(openFile).not.toHaveBeenCalled();
  });

  it("offers recent sessions and actions before anything is typed, and opens the chosen one with the keyboard", () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => ({ results: [] }) })));
    const openSession = vi.fn();
    const newSession = vi.fn();
    const session = (id: string, goal: string, minute: number) => ({
      session_id: id, user_goal: goal, status: "closed", active: false, talked_at: `2026-12-25T10:0${minute}:00Z`,
    });
    render(<SearchDialog sessionId="open" projectId="p" close={() => undefined} openFile={() => undefined}
      openSession={openSession} newSession={newSession}
      sessions={[session("open", "This one", 3), session("old", "Older work", 1), session("new", "Newer work", 2)]} />);
    const box = screen.getByRole("textbox", { name: /Search files/ });
    const shown = () => [...document.querySelectorAll(".pal-i .lbl")].map((row) => row.textContent);
    expect(shown()).toEqual(["Newer work", "Older work", "New session"]);
    fireEvent.keyDown(box, { key: "ArrowDown" });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(openSession).toHaveBeenCalledWith("old");
    fireEvent.keyDown(box, { key: "ArrowDown" });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(newSession).toHaveBeenCalledOnce();
    fireEvent.change(box, { target: { value: "this" } });
    expect(shown()).toEqual(["This one"]);
  });

  it("rejects an empty search before calling the server", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    render(<SearchDialog sessionId="s" projectId="p" close={() => undefined} openFile={() => undefined} />);
    fireEvent.keyDown(screen.getByRole("textbox", { name: /Search files/ }), { key: "Enter" });
    expect(await screen.findByRole("alert")).toHaveProperty("textContent", "Enter a search query.");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("searches as the person types and offers content search", async () => {
    const fetchMock = vi.fn(async () => ({ ok: true, json: async () => ({ results: [{ kind: "content", path: "a.py", line: 2, text: "return a" }] }) }));
    vi.stubGlobal("fetch", fetchMock);
    render(<SearchDialog sessionId={null} projectId="p" close={() => undefined} openFile={() => undefined} />);
    fireEvent.click(screen.getByRole("button", { name: "Search kind" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Content" }));
    fireEvent.change(screen.getByRole("textbox", { name: /Search files/ }), { target: { value: "return" } });
    expect(await screen.findByText("1 result")).toBeTruthy();
    expect(screen.getByText("return a")).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledOnce();
  });

  it("requires a skill id and instructions before saving", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, statusText: "OK", json: async () => ({ skills: [] }) })));
    render(<SkillsPage projectId="ws" />);
    expect(await screen.findByText("No skills.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "New skill" }));
    fireEvent.click(screen.getByRole("button", { name: "Save skill" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Name, when to use it and instructions are required.");
  });

  it("hides the skill form until a workspace is selected", () => {
    render(<SkillsPage projectId={null} />);
    expect(screen.getByText("No project is selected.")).toBeTruthy();
    expect(screen.queryByLabelText(/^Name/)).toBeNull();
    expect(screen.queryByRole("button", { name: "New skill" })).toBeNull();
  });

  it("describes schedule intervals in words and pauses with the switch", async () => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? "GET"} ${url}`);
      return { ok: true, statusText: "OK", json: async () => (init?.method === "POST" ? {} : [
        { id: "j1", name: "Nightly check", prompt: "Run the test suite", status: "active", trigger: { type: "interval", every_seconds: 7200 } },
      ]) };
    }));
    render(<SchedulesPage projectId="p" openSession={async () => undefined} />);
    expect(await screen.findByText("Every 2 hours")).toBeTruthy();
    const toggle = screen.getByRole("switch", { name: "Run Nightly check" });
    expect(toggle.getAttribute("aria-checked")).toBe("true");
    fireEvent.click(toggle);
    await vi.waitFor(() => expect(calls.some((call) => call.startsWith("POST") && call.endsWith("/schedules/j1/pause"))).toBe(true));
  });

  it("keeps a trigger the form does not know when it saves", async () => {
    const bodies: Array<Record<string, unknown>> = [];
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
      if (init?.method === "POST") bodies.push(JSON.parse(String(init.body)));
      return { ok: true, statusText: "OK", json: async () => (init?.method === "POST" ? {} : [
        { id: "j1", name: "Watch", prompt: "Look", status: "active", trigger: { type: "file_change", path: "a.txt" } },
      ]) };
    }));
    render(<SchedulesPage projectId="p" openSession={async () => undefined} />);
    await screen.findByText("Watch");
    fireEvent.click(screen.getByRole("button", { name: /actions|more/i }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Edit" }));
    expect(screen.queryByLabelText("Run every")).toBeNull();
    fireEvent.change(screen.getByLabelText("Prompt"), { target: { value: "Look closely" } });
    fireEvent.click(screen.getByRole("button", { name: "Save schedule" }));
    await vi.waitFor(() => expect(bodies).toEqual([{ name: "Watch", prompt: "Look closely" }]));
  });

  it("shows what each run of a schedule answered", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => ({
      ok: true, statusText: "OK", json: async () => String(url).endsWith("/workspaces/p/schedules/j1/runs")
        ? [{ id: "r1", status: "completed", started_at: 1_700_000_000, result: "Two TODOs are left." }]
        : [{ id: "j1", name: "Review", prompt: "Look", status: "active", trigger: { type: "interval", every_seconds: 7200 } }],
    })));
    render(<SchedulesPage projectId="p" openSession={async () => undefined} />);
    await screen.findByText("Review");
    fireEvent.click(screen.getByRole("button", { name: /actions|more/i }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "History" }));
    expect(await screen.findByText("Two TODOs are left.")).toBeTruthy();
  });

  it("opens what a finished run did as a conversation", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => ({
      ok: true, statusText: "OK", json: async () => {
        if (String(url).endsWith("/runs")) return [{ id: "r1", status: "completed", openable: true }, { id: "r0", status: "completed", openable: false }];
        return [{ id: "j1", name: "Review", prompt: "Look", status: "active", trigger: { type: "interval", every_seconds: 7200 } }];
      },
    })));
    const openSession = vi.fn(async () => undefined);
    render(<SchedulesPage projectId="p" openSession={openSession} />);
    await screen.findByText("Review");
    fireEvent.click(screen.getByRole("button", { name: /actions|more/i }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "History" }));
    fireEvent.click(await screen.findByRole("button", { name: "Open conversation" }));
    await vi.waitFor(() => expect(openSession).toHaveBeenCalledWith("r1"));
  });

  it("runs a schedule at once and shows the run", async () => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? "GET"} ${url}`);
      return { ok: true, statusText: "OK", json: async () => {
        if (init?.method === "POST") return { id: "r2", status: "queued" };
        if (String(url).endsWith("/runs")) return [{ id: "r2", status: "queued" }];
        return [{ id: "j1", name: "Review", prompt: "Look", status: "paused", trigger: { type: "interval", every_seconds: 7200 } }];
      } };
    }));
    render(<SchedulesPage projectId="p" openSession={async () => undefined} />);
    await screen.findByText("Review");
    fireEvent.click(screen.getByRole("button", { name: /actions|more/i }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Run now" }));
    expect((await screen.findByRole("list", { name: "History" })).querySelectorAll("li")).toHaveLength(1);
    expect(calls).toContain("POST /api/v1/workspaces/p/schedules/j1/run");
  });

  it("creates a schedule with an interval in hours", async () => {
    const bodies: Array<Record<string, unknown>> = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === "POST") bodies.push(JSON.parse(String(init.body)));
      return { ok: true, statusText: "OK", json: async () => (init?.method === "POST" ? {} : []) };
    }));
    render(<SchedulesPage projectId="p" openSession={async () => undefined} />);
    fireEvent.click(await screen.findByRole("button", { name: "New schedule" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Digest" } });
    fireEvent.change(screen.getByLabelText("Prompt"), { target: { value: "Summarize changes" } });
    fireEvent.change(screen.getByLabelText("Run every"), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "Interval unit" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "hours" }));
    fireEvent.click(screen.getByRole("button", { name: "Create schedule" }));
    await vi.waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ name: "Digest", trigger: { type: "interval", every_seconds: 10800 } });
  });

  it("creates a schedule for a time on weekdays", async () => {
    const bodies: Array<Record<string, unknown>> = [];
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
      if (init?.method === "POST") bodies.push(JSON.parse(String(init.body)));
      return { ok: true, statusText: "OK", json: async () => (init?.method === "POST" ? {} : []) };
    }));
    render(<SchedulesPage projectId="p" openSession={async () => undefined} />);
    fireEvent.click(await screen.findByRole("button", { name: "New schedule" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Digest" } });
    fireEvent.change(screen.getByLabelText("Prompt"), { target: { value: "Summarize changes" } });
    fireEvent.click(screen.getByRole("radio", { name: "At a time of day" }));
    fireEvent.change(screen.getByLabelText("Time"), { target: { value: "08:30" } });
    for (const day of ["Sat", "Sun"]) fireEvent.click(screen.getByRole("button", { name: day }));
    fireEvent.click(screen.getByRole("button", { name: "Create schedule" }));
    await vi.waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ trigger: { type: "cron", cron: "30 8 * * 1,2,3,4,5" } });
  });

  it("shows reminders, what goes on in a conversation and what starts a new one on one page", async () => {
    const at = new Date();
    at.setHours(23, 59, 0, 0);
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, statusText: "OK", json: async () => [
      { id: "j1", name: "push", prompt: "Push the code", action: "notify", status: "active", trigger: { type: "once", run_at: at.getTime() / 1000 } },
      { id: "j2", name: "CI", prompt: "Look at CI", action: "here", session_id: "s1", status: "active", trigger: { type: "interval", every_seconds: 600 } },
      { id: "j3", name: "Docs", prompt: "Check the docs", action: "new", status: "active", trigger: { type: "interval", every_seconds: 7200 } },
    ] })));
    const openSession = vi.fn(async () => undefined);
    render(<SchedulesPage projectId="p" openSession={openSession} />);
    expect(await screen.findByText("Push the code")).toBeTruthy();
    expect(screen.getByText(/^Today .*59/)).toBeTruthy();
    expect(screen.getAllByText("Reminds you")).toHaveLength(1);
    expect(screen.getAllByText("Goes on in its conversation")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Actions for CI" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Open its conversation" }));
    await vi.waitFor(() => expect(openSession).toHaveBeenCalledWith("s1"));
  });

  it("says that one waits when its conversation was closed at the time", async () => {
    const now = Date.now() / 1000;
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, statusText: "OK", json: async () => [
      { id: "j1", name: "CI", prompt: "a", action: "here", session_id: "s", status: "active", next_run_at: now - 3600, trigger: { type: "interval", every_seconds: 600 } },
      { id: "j2", name: "Docs", prompt: "b", action: "here", session_id: "s", status: "active", next_run_at: now + 600, trigger: { type: "interval", every_seconds: 600 } },
    ] })));
    render(<SchedulesPage projectId="p" openSession={async () => undefined} />);
    expect(await screen.findAllByText("Due, made up for when its conversation is open and free")).toHaveLength(1);
    expect(screen.getAllByText(/^Next /)).toHaveLength(1);
  });

  it("puts what is done after what is still to come", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, statusText: "OK", json: async () => [
      { id: "j1", name: "a", prompt: "Already said", action: "notify", status: "completed", trigger: { type: "once", run_at: 1 } },
      { id: "j2", name: "b", prompt: "Still to come", action: "notify", status: "active", trigger: { type: "interval", every_seconds: 600 } },
    ] })));
    render(<SchedulesPage projectId="p" openSession={async () => undefined} />);
    const later = await screen.findByText("Still to come");
    expect(later.compareDocumentPosition(screen.getByText("Already said"))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it("adds a reminder for one moment, and refuses one that has passed", async () => {
    const bodies: Array<Record<string, unknown>> = [];
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
      if (init?.method === "POST") bodies.push(JSON.parse(String(init.body)));
      return { ok: true, statusText: "OK", json: async () => (init?.method === "POST" ? {} : []) };
    }));
    render(<SchedulesPage projectId="p" openSession={async () => undefined} />);
    fireEvent.click(await screen.findByRole("button", { name: "New schedule" }));
    fireEvent.click(screen.getByRole("radio", { name: "Remind me" }));
    expect(screen.queryByLabelText("Name")).toBeNull();
    fireEvent.change(screen.getByLabelText("What about"), { target: { value: "Push the code" } });
    fireEvent.change(screen.getByLabelText("Date and time"), { target: { value: "2020-01-01T15:00" } });
    fireEvent.click(screen.getByRole("button", { name: "Create schedule" }));
    expect(await screen.findByText("That time has passed.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Date and time"), { target: { value: "2099-01-01T15:00" } });
    fireEvent.click(screen.getByRole("button", { name: "Create schedule" }));
    await vi.waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({
      name: "Push the code", prompt: "Push the code", action: "notify",
      trigger: { type: "once", run_at: new Date("2099-01-01T15:00").getTime() / 1000 },
    });
  });

  it("saves settings from segmented controls", async () => {
    const save = vi.fn(async () => undefined);
    render(<SettingsPage theme="light" inspectorOpen save={save} />);
    fireEvent.click(screen.getByRole("tab", { name: "Appearance" }));
    fireEvent.click(screen.getByRole("radio", { name: "Dark" }));
    await vi.waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("switch", { name: "Inspector open" }));
    await vi.waitFor(() => expect(save).toHaveBeenCalledTimes(2));
    expect(save).toHaveBeenNthCalledWith(1, { theme: "dark" });
    expect(save).toHaveBeenNthCalledWith(2, { inspector_open: false });
  });

  it("shows a server revert conflict and does not send a second overwrite", async () => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? "GET"} ${url}`);
      if (String(url).includes("/review/revert")) {
        return { ok: true, statusText: "OK", json: async () => ({ applied: false, results: [{ path: "a.txt", state: "conflict", result: "bytes changed outside this task" }] }) };
      }
      if (String(url).split("?")[0].endsWith("/review")) {
        return { ok: true, statusText: "OK", json: async () => ({ revision: "session-r1", changes: [{ path: "a.txt", state: "task", origin: "task", can_revert: true }] }) };
      }
      return { ok: true, statusText: "OK", json: async () => ({ local_warning: false, baseline: "head", changes: [{ path: "a.txt", status: "M" }] }) };
    }));
    vi.spyOn(window, "confirm").mockReturnValue(true);
    render(<Inspector state={view("session-a")} sessionId="session-a" open close={() => undefined} />);
    openPanel("changes");
    fireEvent.click(screen.getByRole("radio", { name: "This session" }));
    fireEvent.click(await screen.findByRole("button", { name: /Undo \d+ available changes/ }));
    expect(await screen.findByText(/bytes changed outside this task/)).toBeDefined();
    expect(calls.filter((item) => item.includes("/review/revert"))).toHaveLength(1);
  });
});

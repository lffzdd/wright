import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Inspector } from "../inspector/Inspector";
import type { ViewState } from "../../types";
import { MemoryPage } from "./memory/MemoryPage";
import type { MemoryTab } from "./memory/types";
import { SkillsPage } from "./SkillsPage";
import { SchedulesPage } from "./SchedulesPage";
import { SearchDialog } from "./SearchDialog";
import { SettingsPage } from "./SettingsPage";
import { openPanel } from "../../testing/inspectorPanel";
import { useState } from "react";

function Memory({ projectId, start = "facts" }: { projectId: string | null; start?: MemoryTab }) {
  const [tab, setTab] = useState<MemoryTab>(start);
  return <MemoryPage projectId={projectId} tab={tab} onTab={setTab} />;
}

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
      session_id: id, user_goal: goal, status: "closed", active: false, saved_at: `2026-12-25T10:0${minute}:00Z`,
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

  it("groups facts by how they reach the agent and asks to review quarantined ones", async () => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? "GET"} ${url}`);
      return { ok: true, statusText: "OK", json: async () => ({
        facts: [
          { id: "f-1", content: "Answer in Chinese.", kind: "preference", space_id: "global", tier: "pinned", status: "active", sensitivity: "personal", origin: "user_stated", revision: 1 },
          { id: "f-2", content: "Deploy host is db.corp.internal.", kind: "fact", space_id: "repo:p", tier: "archived", status: "quarantined", sensitivity: "none", origin: "external", revision: 1 },
        ],
        episodes: [], commitments: [], changes: [],
      }) };
    }));
    render(<Memory projectId="ws" />);
    expect(await screen.findByText("Answer in Chinese.")).toBeTruthy();
    expect(vi.mocked(fetch).mock.calls[0][0]).toBe("/api/v1/workspaces/ws/memory");
    expect(within(screen.getByRole("region", { name: "Always on" })).getByText("Answer in Chinese.")).toBeTruthy();
    // The tier filter narrows the list to one group.
    fireEvent.click(screen.getByRole("radio", { name: "On demand 0" }));
    expect(screen.getByText("No facts here.")).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: "All 1" }));
    // The card keeps type, scope and use; source and sensitivity wait in the details.
    const card = screen.getByText("Answer in Chinese.").closest("button") as HTMLButtonElement;
    expect(card.textContent).not.toContain("Personal");
    fireEvent.click(card);
    expect(screen.getByText("Source")).toBeTruthy();
    expect(screen.getByText("Personal")).toBeTruthy();
    const review = screen.getByRole("region", { name: "1 facts came from tool output" });
    expect(within(review).getByText("Deploy host is db.corp.internal.")).toBeTruthy();
    fireEvent.click(within(review).getByRole("button", { name: "Keep" }));
    await vi.waitFor(() => expect(calls).toContain("POST /api/v1/workspaces/ws/memory/facts/f-2/confirm"));
  });

  it("shows what an episode taught once it is open, and finds it by that", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({
      ok: true, statusText: "OK", json: async () => ({
        facts: [], commitments: [], changes: [], episodes: [
          { id: "ep-1", goal: "Run the browser tests", status: "completed", outcome: "Passed", created_at: "2026-12-01T10:00:00Z",
            links: {}, lessons: [{ lesson: "Add --group e2e", applies_when: "running tests/e2e_web" }] },
          { id: "ep-2", goal: "Rename a file", status: "completed", outcome: "Done", created_at: "2026-12-01T09:00:00Z", links: {} },
        ],
      }),
    })));
    render(<Memory projectId="ws" start="episodes" />);
    const episode = await screen.findByRole("button", { name: /Run the browser tests.*Learned/ });
    expect(screen.queryByText("Add --group e2e")).toBeNull();
    fireEvent.click(episode);
    expect(screen.getByText("Add --group e2e")).toBeTruthy();
    expect(screen.getByText("Applies when: running tests/e2e_web")).toBeTruthy();
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "--group" } });
    expect(screen.queryByText("Rename a file")).toBeNull();
    expect(screen.getByText("Run the browser tests")).toBeTruthy();
  });

  it("lets the reader confirm what the agent worked out on its own", async () => {
    const calls: string[] = [];
    const inferred = { kind: "fact", space_id: "repo:p", tier: "archived", status: "active", sensitivity: "none", origin: "agent_inferred", revision: 1 };
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? "GET"} ${url}`);
      return { ok: true, statusText: "OK", json: async () => ({
        facts: [{ ...inferred, id: "f-1", content: "Production runs Python 3.10." }, { ...inferred, id: "f-2", content: "CI uses uv." }],
        episodes: [], commitments: [],
        changes: [{ id: 1, actor: "extractor", action: "create", target_id: "f-1", target_type: "fact" }],
      }) };
    }));
    render(<Memory projectId="ws" />);
    const late = (await screen.findByText("Production runs Python 3.10.")).closest("li") as HTMLElement;
    expect(within(late).getByText("Added afterwards")).toBeTruthy();
    expect(within(screen.getByText("CI uses uv.").closest("li") as HTMLElement).getByText("Agent inferred")).toBeTruthy();
    fireEvent.click(within(late).getByRole("button", { name: "Confirm" }));
    await vi.waitFor(() => expect(calls).toContain("POST /api/v1/workspaces/ws/memory/facts/f-1/confirm"));
  });

  it("opens on the kind it was asked for and says when that is saved and used", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({
      ok: true, statusText: "OK", json: async () => ({ facts: [], episodes: [], commitments: [], changes: [] }),
    })));
    render(<Memory projectId="ws" start="commitments" />);
    expect((await screen.findByRole("tab", { name: /Commitments/ })).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByText("From a week before it is due, the agent brings it up.")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "History" }));
    expect(screen.queryByText("Saved")).toBeNull();
  });

  it("explains that memory needs a workspace instead of showing an unusable form", () => {
    render(<Memory projectId={null} />);
    expect(screen.getByText("No project is selected.")).toBeTruthy();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("tablist")).toBeNull();
  });

  it("edits a fact in place with the revision it read", async () => {
    const patches: Array<Record<string, unknown>> = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === "PATCH") patches.push(JSON.parse(String(init.body)));
      return { ok: true, statusText: "OK", json: async () => ({
        facts: [{ id: "f-1", content: "Use uv, never pip install globally.", kind: "feedback", space_id: "repo:p", tier: "indexed", status: "active", sensitivity: "none", origin: "user_stated", revision: 2 }],
        episodes: [], commitments: [], changes: [],
      }) };
    }));
    render(<Memory projectId="ws" />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const editor = screen.getByLabelText("Fact") as HTMLTextAreaElement;
    expect(editor.value).toBe("Use uv, never pip install globally.");
    fireEvent.change(editor, { target: { value: "Use uv only." } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await vi.waitFor(() => expect(patches).toHaveLength(1));
    expect(patches[0]).toMatchObject({ content: "Use uv only.", expected_revision: 2 });
  });

  it("shows a change as a sentence with its field diff and undoes it", async () => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? "GET"} ${url}`);
      return { ok: true, statusText: "OK", json: async () => ({
        facts: [], episodes: [], commitments: [],
        changes: [{ id: 7, at: new Date().toISOString(), actor: "user", action: "update", target_id: "f-1", target_type: "fact", summary: "Use uv.",
          fields: [{ name: "tier", before: "indexed", after: "pinned" }], note: "", reverted: false, forgotten: false, undoable: true }],
      }) };
    }));
    render(<Memory projectId="ws" />);
    fireEvent.click(await screen.findByRole("tab", { name: "History" }));
    expect(screen.getByText("You edited a fact")).toBeTruthy();
    expect(screen.getByText("Indexed")).toBeTruthy();
    expect(screen.getByText("Always on")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await vi.waitFor(() => expect(calls).toContain("POST /api/v1/workspaces/ws/memory/changes/7/revert"));
  });

  it("adds a commitment with a due date", async () => {
    const posts: Array<Record<string, unknown>> = [];
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
      if (init?.method === "POST") posts.push(JSON.parse(String(init.body)));
      return { ok: true, statusText: "OK", json: async () => ({ facts: [], episodes: [], commitments: [], changes: [] }) };
    }));
    render(<Memory projectId="ws" />);
    fireEvent.click(await screen.findByRole("tab", { name: /Commitments/ }));
    fireEvent.click(screen.getByRole("button", { name: "New commitment" }));
    fireEvent.change(screen.getByLabelText("Commitment"), { target: { value: "Rotate staging keys" } });
    fireEvent.change(screen.getByLabelText("Due date"), { target: { value: "2026-12-01" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await vi.waitFor(() => expect(posts).toEqual([{ content: "Rotate staging keys", due: "2026-12-01" }]));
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
        if (String(url).endsWith("/runs/r1/open")) return { session_id: "r1" };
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

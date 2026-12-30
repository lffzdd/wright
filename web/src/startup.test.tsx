import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { idleAnswer } from "./testing/idleAnswer";
import App from "./App";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  window.location.hash = "";
  history.replaceState(null, "", "/");
  localStorage.clear();
});

beforeAll(() => { Element.prototype.scrollTo = vi.fn(); });

describe("web startup", () => {
  it("refreshes real inspector metadata and scales context segments against the window limit", async () => {
    let snapshots = 0;
    vi.stubGlobal("WebSocket", class {
      static OPEN = 1;
      readyState = 1;
      close() {}
    });
    const session = { session_id: "live-design", active: true, status: "idle", user_goal: "Real task" };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (idleAnswer(path)) return jsonResponse(idleAnswer(path));
      if (path.includes("/preferences")) return jsonResponse({ interface_language: "en", theme: "dark", inspector_open: true });
      if (path.includes("/workspaces")) return jsonResponse({ selected_project_id: "p", projects: [] });
      if (path.includes("/project")) return jsonResponse({ project_id: "p", name: "Real project" });
      if (path.includes("/snapshot")) {
        snapshots += 1;
        return jsonResponse({
          stream_id: "real-stream", last_seq: 0, session, history: [], timeline: [], active_turn: null,
          plan: {}, pending_interactions: [], usage: {},
          context_breakdown: snapshots > 1 ? { total: 32000, limit: 128000, categories: [{ id: "history", tokens: 32000, share: 1 }] } : { total: 0, limit: 128000, categories: [] },
          accessed_files: snapshots > 1 ? [{ path: "web/src/App.tsx", access: "read" }] : [],
        });
      }
      if (path.startsWith("/api/v1/sessions?")) return jsonResponse([session]);
      return jsonResponse({ changes: [], skills: [], rules: [] });
    }));
    render(<App />);
    await screen.findByRole("button", { name: /^Files\s*1 used in this session$/ });
    expect(screen.getByRole("meter").getAttribute("aria-valuenow")).toBe("25");
    expect(screen.getByRole("heading", { name: "Real task" })).toBeTruthy();
    expect(snapshots).toBeGreaterThan(1);
  });

  it("sends what was sent before the page had signed in", async () => {
    vi.stubGlobal("WebSocket", class { close() {} });
    history.replaceState(null, "", "/#bootstrap=once");
    const exchanges: Array<() => void> = [];
    let signedIn = false;
    let created = 0;
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
      const path = String(input);
      if (path.includes("/auth/exchange")) {
        await new Promise<void>((resolve) => { exchanges.push(resolve); });
        signedIn = true;
        return jsonResponse({});
      }
      if (!signedIn) return jsonResponse({ detail: "authentication required" }, 401);
      if (idleAnswer(path)) return jsonResponse(idleAnswer(path));
      if (path.endsWith("/sessions") && options?.method === "POST") {
        created += 1;
        return jsonResponse({ session: { session_id: "early", active: true } });
      }
      if (path.includes("/workspaces")) return jsonResponse({ selected_project_id: "p", projects: [] });
      if (path.includes("/project")) return jsonResponse({ project_id: "p", name: "demo", project_root: "/tmp/demo" });
      if (path.includes("/sessions?")) return jsonResponse([]);
      return jsonResponse({});
    }));
    render(<App />);
    fireEvent.change(screen.getByRole("textbox", { name: /instruct|message/i }), { target: { value: "at once" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(exchanges.length).toBeGreaterThan(0));
    await new Promise((resolve) => setTimeout(resolve, 20));
    exchanges.forEach((done) => done());
    await waitFor(() => expect(created).toBe(1));
  });

  it("stays with what was sent before the page had loaded", async () => {
    vi.stubGlobal("WebSocket", class { close() {} });
    let answer: ((response: Response) => void) | null = null;
    let create: ((response: Response) => void) | null = null;
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
      const path = String(input);
      if (idleAnswer(path)) return jsonResponse(idleAnswer(path));
      if (path.endsWith("/sessions") && options?.method === "POST") {
        return new Promise<Response>((resolve) => { create = resolve; });
      }
      if (path.includes("/workspaces")) return jsonResponse({ selected_project_id: "p", projects: [] });
      if (path.includes("/project")) return new Promise<Response>((resolve) => { answer = resolve; });
      if (path.includes("/snapshot")) return jsonResponse({ detail: "authentication required" }, 401);
      if (path.includes("/sessions?")) return jsonResponse([]);
      return jsonResponse({});
    }));
    render(<App />);
    await waitFor(() => expect(answer).toBeTruthy());
    const composer = screen.getByRole("textbox", { name: /instruct|message/i });
    fireEvent.change(composer, { target: { value: "at once" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(create).toBeTruthy());
    answer!(jsonResponse({ project_id: "p", name: "demo", project_root: "/tmp/demo" }));
    await screen.findByText("No conversations yet.");
    // The same box: a key pressed while a new one took its place would be lost.
    expect(composer.isConnected).toBe(true);
    // Not an empty box that hides what is on its way.
    expect((screen.getByRole("textbox", { name: /instruct|message/i }) as HTMLTextAreaElement).value).toBe("at once");
    create!(jsonResponse({ session: { session_id: "early", active: true } }));
    await waitFor(() => expect(Object.values({ ...localStorage })).toContain("early"));
    await waitFor(() => expect(screen.queryByText(/The all-rounder/)).toBeNull());
  });

  it("shows the session that Wright was started with, not the one last viewed", async () => {
    window.location.hash = "#bootstrap=secret&session=started";
    vi.stubGlobal("WebSocket", class { close() {} });
    const shown: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (idleAnswer(path)) return jsonResponse(idleAnswer(path));
      if (path.includes("/workspaces")) return jsonResponse({ selected_project_id: "p", projects: [] });
      if (path.includes("/project")) return jsonResponse({ project_id: "p", name: "demo", project_root: "/tmp/demo" });
      if (path.includes("/snapshot")) {
        shown.push(path);
        return jsonResponse({ detail: "authentication required" }, 401);
      }
      if (path.includes("/sessions?")) {
        return jsonResponse([
          { session_id: "started", active: true, talked_at: "2026-01-01" },
          { session_id: "newest", active: true, talked_at: "2026-02-01" },
        ]);
      }
      return jsonResponse({});
    }));
    render(<App />);
    await waitFor(() => expect(shown.length).toBeGreaterThan(0));
    expect(shown.every((path) => path.includes("/sessions/started/"))).toBe(true);
    expect(window.location.hash).toBe("");
  });

  it("calls APIs only after the bootstrap exchange resolves", async () => {
    window.location.hash = "#bootstrap=secret";
    let release = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input);
      if (idleAnswer(path)) return jsonResponse(idleAnswer(path));
      calls.push(`${init?.method ?? "GET"} ${path}`);
      if (path.includes("/auth/exchange")) {
        await gate;
        return jsonResponse({ ok: true });
      }
      if (path.includes("/preferences")) {
        return jsonResponse({
          interface_language: "en",
          supported: [],
          note: "",
          theme: "dark",
          inspector_open: true,
        });
      }
      if (path.includes("/workspaces")) return jsonResponse({ selected_project_id: "p", projects: [] });
      if (path.includes("/project")) return jsonResponse({ project_id: "p", name: "demo", git: true, project_root: "/tmp/demo" });
      if (path.includes("/sessions")) return jsonResponse([]);
      return jsonResponse({});
    }));

    render(<App />);
    await waitFor(() => expect(calls.some((call) => call.includes("/auth/exchange"))).toBe(true));
    expect(calls.filter((call) => !call.includes("/auth/exchange"))).toEqual([]);

    release();
    await waitFor(() => expect(screen.getAllByText("demo").length).toBeGreaterThan(0));
    expect(screen.getByRole("heading", { level: 1, name: "New session" })).toBeTruthy();
    expect(document.querySelector(".welcome-body .environment-choice")).toBeTruthy();
    expect(document.querySelector(".composer .environment-choice")).toBeNull();
    expect(screen.queryByText(/Offline/)).toBeNull();
    expect(document.getElementById("workspace-inspector")).toBeNull();
    const exchangeAt = calls.findIndex((call) => call.includes("/auth/exchange"));
    const preferencesAt = calls.findIndex((call) => call.includes("/api/v1/preferences"));
    const projectAt = calls.findIndex((call) => call.includes("/api/v1/project"));
    const sessionsAt = calls.findIndex((call) => call.includes("/api/v1/sessions"));
    expect(exchangeAt).toBeGreaterThanOrEqual(0);
    expect(preferencesAt).toBeGreaterThan(exchangeAt);
    expect(projectAt).toBeGreaterThan(exchangeAt);
    expect(sessionsAt).toBeGreaterThan(exchangeAt);
  });

  it("signs in again when the address of a restarted Wright is opened in the same tab", async () => {
    const tokens: string[] = [];
    const shown: string[] = [];
    vi.stubGlobal("WebSocket", class { close() {} });
    const session = { session_id: "s1", active: true, status: "idle", user_goal: "Real task" };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input);
      if (idleAnswer(path)) return jsonResponse(idleAnswer(path));
      if (path.includes("/auth/exchange")) {
        tokens.push(JSON.parse(String(init?.body)).token);
        return jsonResponse({ ok: true });
      }
      if (path.includes("/workspaces")) return jsonResponse({ selected_project_id: "p", projects: [] });
      if (path.includes("/project")) return jsonResponse({ project_id: "p", name: "demo", git: true, project_root: "/tmp/demo" });
      if (path.includes("/snapshot")) shown.push(path);
      if (path.includes("/snapshot")) {
        if (!tokens.length) return jsonResponse({ detail: "authentication required" }, 401);
        return jsonResponse({
          stream_id: "s", last_seq: 0, session: { ...session, session_id: "other" }, history: [], timeline: [],
          active_turn: null, plan: {}, pending_interactions: [], usage: {},
        });
      }
      if (path.includes("/sessions?")) return jsonResponse([session]);
      return jsonResponse({});
    }));
    render(<App />);
    await screen.findByRole("alert");

    window.location.hash = "#bootstrap=next&session=other";
    await waitFor(() => expect(tokens).toEqual(["next"]));
    await waitFor(() => expect(shown.at(-1)).toContain("/sessions/other/"));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(window.location.hash).toBe("");
  });

  it("does not poll sessions when startup is unauthorized", async () => {
    const intervals: number[] = [];
    vi.spyOn(window, "setInterval").mockImplementation(((handler: TimerHandler, timeout?: number) => {
      intervals.push(timeout ?? 0);
      return 0 as unknown as ReturnType<typeof window.setInterval>;
    }) as typeof window.setInterval);
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ detail: "authentication required" }, 401)));

    render(<App />);
    await waitFor(() => expect(screen.getByText("Sign in again")).toBeTruthy());
    expect(screen.getByText(/Open the address Wright printed/)).toBeTruthy();
    expect(intervals).not.toContain(5_000);
  });

  it("restores the latest session instead of a blank draft", async () => {
    window.location.hash = "#bootstrap=secret";
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (idleAnswer(path)) return jsonResponse(idleAnswer(path));
      if (path.includes("/auth/exchange")) return jsonResponse({ ok: true });
      if (path.includes("/preferences")) {
        return jsonResponse({
          interface_language: "en",
          supported: [],
          note: "",
          theme: "dark",
          inspector_open: true,
        });
      }
      if (path.includes("/workspaces")) return jsonResponse({
        selected_project_id: "p",
        projects: [{ project_id: "p", name: "demo", selected: true, root: "/tmp/demo" }],
      });
      if (path.includes("/project")) return jsonResponse({ project_id: "p", name: "demo", git: true, project_root: "/tmp/demo" });
      if (path.includes("/preview")) {
        return jsonResponse({
          session: { session_id: "abc123", user_goal: "Fix Redis leak", active: false, status: "closed", recoverable: true },
          history: [],
          timeline: [{ id: "u1", kind: "text", role: "user", text: "Fix Redis leak" }],
        });
      }
      if (path.includes("/sessions")) return jsonResponse([
        { session_id: "abc123", user_goal: "Fix Redis leak", active: false, status: "closed", talked_at: "2026-09-29 12:00:00" },
      ]);
      return jsonResponse({});
    }));

    render(<App />);
    await waitFor(() => expect(screen.getByRole("heading", { name: "Fix Redis leak" })).toBeTruthy());
    expect(screen.getByLabelText("Message Wright").hasAttribute("disabled")).toBe(false);
    expect(screen.queryByText(/Offline/)).toBeNull();
    const head = document.querySelector(".conversation-head") as HTMLElement;
    expect(within(head).getByRole("button", { name: "Copy conversation as Markdown" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Download as Markdown" })).toBeTruthy();
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(within(head).queryByRole("button", { name: "Session actions" })).toBeNull();
    fireEvent.click(within(document.querySelector(".sidebar") as HTMLElement).getByRole("button", { name: "Session actions" }));
    expect(screen.getByRole("menuitem", { name: "Rename" })).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: "Archive" })).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: "Delete" })).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: "Stop and close" })).toBeTruthy();
    expect(screen.queryByText("#abc123")).toBeNull();
  });

  it("keeps the new session that was asked for while the page was still loading", async () => {
    let list = () => {};
    const listed = new Promise<void>((resolve) => { list = resolve; });
    const read: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (idleAnswer(path)) return jsonResponse(idleAnswer(path));
      read.push(path);
      if (path.includes("/workspaces")) return jsonResponse({ selected_project_id: "p", projects: [] });
      if (path.includes("/project")) return jsonResponse({ project_id: "p", name: "demo", project_root: "/tmp/demo" });
      if (path.includes("/sessions?")) {
        await listed;
        return jsonResponse([{ session_id: "abc123", user_goal: "Fix Redis leak", active: false, talked_at: "2026-09-29" }]);
      }
      return jsonResponse({});
    }));
    render(<App />);
    await waitFor(() => expect(read.some((path) => path.includes("/sessions?"))).toBe(true));
    fireEvent.click(screen.getAllByRole("button", { name: /^New session/ })[0]);
    list();
    expect(await within(screen.getByRole("navigation", { name: "Recent sessions" })).findByText("Fix Redis leak")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "What can I do for you?" })).toBeTruthy();
    expect(read.some((path) => path.includes("/preview"))).toBe(false);
  });

  it("archives a session out of the list, restores it, and deletes it after confirming", async () => {
    let rows = [
      { session_id: "abc123", user_goal: "Fix Redis leak", active: false, status: "closed", talked_at: "2026-09-29 12:00:00" },
    ];
    let archived: typeof rows = [];
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input);
      if (idleAnswer(path)) return jsonResponse(idleAnswer(path));
      const method = init?.method ?? "GET";
      calls.push(`${method} ${path}`);
      if (path.includes("/preferences")) return jsonResponse({ interface_language: "en", theme: "dark", inspector_open: true });
      if (path.includes("/workspaces")) return jsonResponse({
        selected_project_id: "p", projects: [{ project_id: "p", name: "demo", selected: true, root: "/tmp/demo" }],
      });
      if (path.includes("/project")) return jsonResponse({ project_id: "p", name: "demo", project_root: "/tmp/demo" });
      if (path.includes("/preview")) return jsonResponse({ session: { ...rows[0], session_id: "abc123", recoverable: true }, history: [], timeline: [] });
      if (path.includes("/abc123/archive")) { archived = rows; rows = []; return jsonResponse({ removed: false }); }
      if (path.includes("/abc123/unarchive")) { rows = archived; archived = []; return jsonResponse({ archived: false }); }
      if (method === "DELETE" && path.includes("/sessions/abc123")) { rows = []; archived = []; return jsonResponse({ deleted: true }); }
      if (path.includes("/sessions")) return jsonResponse(path.includes("archived=true") ? archived : rows);
      return jsonResponse({});
    }));

    render(<App />);
    const rail = () => document.querySelector(".sidebar") as HTMLElement;
    await within(rail()).findByText("Fix Redis leak");
    fireEvent.click(within(rail()).getByRole("button", { name: "Session actions" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Archive" }));
    fireEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Archive" }));
    await waitFor(() => expect(within(rail()).queryByRole("button", { name: "Fix Redis leak" })).toBeNull());

    fireEvent.click(within(rail()).getByRole("button", { name: "Archived" }));
    fireEvent.click(await within(rail()).findByRole("button", { name: "Restore “Fix Redis leak”" }));
    await waitFor(() => expect(calls).toContain("POST /api/v1/sessions/abc123/unarchive"));
    await within(rail()).findByText("No archived sessions");
    expect(within(rail()).getByText("Fix Redis leak")).toBeTruthy();

    fireEvent.click(within(rail()).getByRole("button", { name: "Session actions" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
    const confirm = await screen.findByRole("alertdialog");
    expect(within(confirm).getByText(/removed for good/)).toBeTruthy();
    fireEvent.click(within(confirm).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(calls.some((call) => call.startsWith("DELETE /api/v1/sessions/abc123"))).toBe(true));
    await waitFor(() => expect(within(rail()).queryByText("Fix Redis leak")).toBeNull());
  });

  it.each(["fixture", "empty"])("uses the production workspace even with the old visual=%s query", async (visual) => {
    history.replaceState(null, "", `/?visual=${visual}`);
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (idleAnswer(path)) return jsonResponse(idleAnswer(path));
      calls.push(path);
      if (path.includes("/preferences")) return jsonResponse({ interface_language: "en", theme: "dark", inspector_open: true });
      if (path.includes("/workspaces")) return jsonResponse({ selected_project_id: "real-project", projects: [] });
      if (path.includes("/project")) return jsonResponse({ project_id: "real-project", name: "Actual workspace" });
      if (path.includes("/sessions")) return jsonResponse([]);
      return jsonResponse({});
    }));
    render(<App />);
    await screen.findAllByText("Actual workspace");
    expect(calls).toContain("/api/v1/project");
    expect(calls).toContain("/api/v1/sessions?all_projects=true");
    expect(screen.queryByText("api-gateway")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Settings" })).toBeTruthy();
    expect(screen.getByRole("dialog", { name: "Settings" })).toBeTruthy();
  });
});

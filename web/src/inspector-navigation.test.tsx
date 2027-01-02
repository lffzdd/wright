import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import { idleAnswer } from "./testing/idleAnswer";
import App from "./App";
import { openPanel } from "./testing/inspectorPanel";
import { messageText, typeMessage } from "./testing/messageBox";

beforeAll(() => { Element.prototype.scrollTo = vi.fn(); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); localStorage.clear(); });

function boot(compact: boolean, permission = false, changedFile = false, timeline: unknown[] = []) {
  vi.stubGlobal("matchMedia", vi.fn(() => ({ matches: compact, addEventListener: vi.fn(), removeEventListener: vi.fn() })));
  const session = { session_id: "history", user_goal: "Review task", active: permission, status: permission ? "waiting_for_input" : "closed", execution_root: "/tmp/demo" };
  const calls: Array<{ path: string; init?: RequestInit }> = [];
  const diff = "--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-before\n+after\n";
  const snapshot = {
    stream_id: "s", last_seq: 0, session, history: [], timeline: [], active_turn: null, plan: {}, usage: {},
    pending_interactions: [{ request_id: "approval", kind: "permission", choices: [{ id: "deny", label: "Deny" }] }],
  };
  const responseFor = (path: string, init?: RequestInit): unknown => {
    if (path.includes("/preferences")) {
      const patch = init?.body ? JSON.parse(String(init.body)) as Record<string, unknown> : {};
      return {
        interface_language: "en",
        theme: "dark",
        inspector_open: typeof patch.inspector_open === "boolean" ? patch.inspector_open : true,
        inspector_width: typeof patch.inspector_width === "number" ? patch.inspector_width : null,
      };
    }
    if (path.includes("/workspaces")) {
      return { selected_project_id: "p", projects: [{ project_id: "p", root: "/tmp/demo", name: "demo" }] };
    }
    if (path === "/api/v1/project") return { project_id: "p", name: "demo" };
    if (changedFile && path.split("?")[0].endsWith("/changes/a.txt")) {
      return { path: "a.txt", binary: false, truncated: false, revision: "r1", patch: diff };
    }
    if (changedFile && /\/changes(\?scope=unstaged.*)?$/.test(path)) {
      return {
        changes: [{ path: "a.txt", status: "M", additions: 1, deletions: 1 }], revision: "r1", baseline: "HEAD", git: true,
      };
    }
    if (path.includes("/preview")) return { session, history: [], timeline, usage: {} };
    if (path.endsWith("/snapshot")) return snapshot;
    if (path.startsWith("/api/v1/sessions?")) return [session];
    return { changes: [], skills: [], rules: [], entries: [] };
  };
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input); calls.push({ path, init });
    const body = idleAnswer(path) ?? responseFor(path, init);
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
  render(<App />);
  return calls;
}

it("opens a compact inspector with the first shortcut and closes its backdrop on Escape", async () => {
  boot(true);
  await screen.findByRole("heading", { name: "Review task" });
  await waitFor(() => expect(document.querySelector(".inspector.is-closed")).toBeTruthy());
  const opener = screen.getByRole("button", { name: /^Open inspector/ });
  opener.focus();
  fireEvent.keyDown(window, { key: "j", ctrlKey: true });
  expect(opener.getAttribute("aria-expanded")).toBe("true");
  expect(document.querySelector(".inspector-backdrop")).toBeTruthy();
  expect(document.querySelector(".inspector.narrow-open.is-closed")).toBeNull();
  fireEvent.keyDown(window, { key: "Escape" });
  expect(document.querySelector(".inspector-backdrop")).toBeNull();
  expect(opener.getAttribute("aria-expanded")).toBe("false");
  expect(document.activeElement).toBe(opener);
});

it("closes search with Escape without denying the background permission", async () => {
  const send = vi.fn();
  vi.stubGlobal("WebSocket", class { static OPEN = 1; readyState = 1; send = send; close() {} });
  boot(false, true);
  await screen.findByRole("heading", { name: "Review task" });
  fireEvent.keyDown(window, { key: "k", ctrlKey: true });
  const dialog = await screen.findByRole("dialog");
  fireEvent.keyDown(dialog, { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(send).not.toHaveBeenCalled();
  fireEvent.keyDown(window, { key: "Escape" });
  expect(send).toHaveBeenCalledOnce();
  expect(JSON.parse(send.mock.calls[0][0])).toMatchObject({ type: "interaction.respond", request_id: "approval", answer: "deny" });
});

it("closes the settings dialog with Escape without denying the background permission", async () => {
  const send = vi.fn();
  vi.stubGlobal("WebSocket", class { static OPEN = 1; readyState = 1; send = send; close() {} });
  boot(false, true);
  await screen.findByRole("heading", { name: "Review task" });
  const opener = screen.getByRole("button", { name: "Settings" });
  fireEvent.click(opener);
  expect(await screen.findByRole("heading", { level: 1, name: "Settings" })).toBeTruthy();
  expect(document.querySelector(".workspace-grid")?.hasAttribute("inert")).toBe(true);
  fireEvent.keyDown(screen.getByRole("searchbox", { name: "Search settings" }), { key: "Escape" });
  expect(document.querySelector(".workspace-grid")?.hasAttribute("inert")).toBe(false);
  expect(await screen.findByRole("heading", { name: "Review task" })).toBeTruthy();
  const fallback = document.querySelector(".rail-toggle");
  expect(fallback).toBeTruthy();
  await waitFor(() => expect(document.activeElement).toBe(fallback));
  expect(send).not.toHaveBeenCalled();
  fireEvent.keyDown(window, { key: "Escape" });
  expect(send).toHaveBeenCalledOnce();
  expect(JSON.parse(send.mock.calls[0][0])).toMatchObject({ type: "interaction.respond", request_id: "approval", answer: "deny" });
});

it("starts renaming when the session title is clicked", async () => {
  boot(false);
  await screen.findByRole("heading", { name: "Review task" });
  const title = document.querySelector<HTMLElement>(".conversation-head .crumbs .title")!;
  fireEvent.click(title);
  expect(title.getAttribute("contenteditable")).toBe("true");
  expect(title.textContent).toBe("Review task");
});

it("toggles the desktop inspector from the header and saves both directions", async () => {
  const calls = boot(false);
  await screen.findByRole("heading", { name: "Review task" });
  const toggle = document.querySelector<HTMLButtonElement>("button[aria-controls=workspace-inspector]")!;
  fireEvent.click(toggle);
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(toggle);
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
  await waitFor(() => expect(calls.filter((call) => call.init?.method === "PUT").map((call) => JSON.parse(String(call.init?.body)))).toEqual([{ inspector_open: false }, { inspector_open: true }]));
});

it("appends diff feedback to the selected session draft without sending a turn", async () => {
  const send = vi.fn();
  vi.stubGlobal("WebSocket", class { static OPEN = 1; readyState = 1; send = send; close() {} });
  const calls = boot(false, true, true);
  await screen.findByRole("heading", { name: "Review task" });
  typeMessage(screen.getByRole("textbox", { name: "Message Wright" }), "Existing draft");
  openPanel("changes");
  fireEvent.click(await screen.findByRole("button", { name: /M\s*a.txt/ }));
  fireEvent.click(await screen.findByRole("button", { name: "Comment on New line 1" }));
  fireEvent.change(screen.getByRole("textbox", { name: "Give feedback" }), { target: { value: "Keep the original name" } });
  fireEvent.click(screen.getByRole("button", { name: "Add to message" }));
  const draft = screen.getByRole("textbox", { name: "Message Wright" });
  expect(messageText(draft)).toContain("Existing draft");
  expect(messageText(draft)).toContain("a.txt:1 (New)");
  expect(messageText(draft)).toContain("Keep the original name");
  expect(send).not.toHaveBeenCalled();
  expect(calls.some((call) => call.init?.method === "POST")).toBe(false);
});

it("shows one compact drawer at a time without changing the desktop visibility preference", async () => {
  const calls = boot(true);
  await screen.findByRole("heading", { name: "Review task" });
  fireEvent.click(screen.getByRole("button", { name: /^Open inspector/ }));
  fireEvent.click(screen.getByRole("button", { name: "Open sessions" }));
  expect(document.querySelector(".inspector-backdrop")).toBeNull();
  expect(document.querySelector(".sidebar-backdrop")).toBeTruthy();
  fireEvent.keyDown(window, { key: "j", ctrlKey: true });
  expect(document.querySelector(".sidebar-backdrop")).toBeNull();
  fireEvent.keyDown(window, { key: "b", ctrlKey: true });
  expect(document.querySelector(".inspector-backdrop")).toBeNull();
  expect(document.querySelector(".sidebar-backdrop")).toBeTruthy();
  expect(calls.filter((call) => call.init?.method === "PUT").every((call) => JSON.parse(String(call.init?.body)).inspector_open === true)).toBe(true);
});

it("resizes the desktop inspector and persists width", async () => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 1440 });
  const calls = boot(false);
  await screen.findByRole("heading", { name: "Review task" });
  const grid = document.querySelector<HTMLElement>(".workspace-grid")!;
  expect(grid.style.getPropertyValue("--inspector-width")).toBe("440px");
  const handle = screen.getByRole("separator", { name: "Resize inspector" });
  fireEvent.pointerDown(handle, { button: 0, clientX: 900, pointerId: 1 });
  fireEvent.pointerMove(handle, { clientX: 860, pointerId: 1 });
  expect(grid.style.getPropertyValue("--inspector-width")).toBe("480px");
  fireEvent.pointerUp(handle, { clientX: 860, pointerId: 1 });
  await waitFor(() => expect(calls.some((call) => call.init?.method === "PUT" && JSON.parse(String(call.init?.body)).inspector_width === 480)).toBe(true));
  fireEvent.doubleClick(handle);
  await waitFor(() => expect(grid.style.getPropertyValue("--inspector-width")).toBe("440px"));
});

it("resizes the desktop session list from its right edge and persists width", async () => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 1440 });
  const calls = boot(false);
  await screen.findByRole("heading", { name: "Review task" });
  const grid = document.querySelector<HTMLElement>(".workspace-grid")!;
  expect(grid.style.getPropertyValue("--sidebar-width")).toBe("264px");
  const handle = screen.getByRole("separator", { name: "Resize session list" });
  fireEvent.pointerDown(handle, { button: 0, clientX: 264, pointerId: 1 });
  fireEvent.pointerMove(handle, { clientX: 300, pointerId: 1 });
  expect(grid.style.getPropertyValue("--sidebar-width")).toBe("300px");
  fireEvent.pointerUp(handle, { clientX: 300, pointerId: 1 });
  await waitFor(() => expect(calls.some((call) => call.init?.method === "PUT" && JSON.parse(String(call.init?.body)).sidebar_width === 300)).toBe(true));
  fireEvent.pointerDown(handle, { button: 0, clientX: 300, pointerId: 2 });
  fireEvent.pointerMove(handle, { clientX: 0, pointerId: 2 });
  expect(grid.style.getPropertyValue("--sidebar-width")).toBe("180px");
  fireEvent.pointerUp(handle, { clientX: 0, pointerId: 2 });
  fireEvent.doubleClick(handle);
  await waitFor(() => expect(grid.style.getPropertyValue("--sidebar-width")).toBe("264px"));
});

it("folds the desktop session list from the top bar and with the shortcut, and remembers it", async () => {
  const calls = boot(false);
  await screen.findByRole("heading", { name: "Review task" });
  const grid = document.querySelector<HTMLElement>(".workspace-grid")!;
  fireEvent.click(screen.getByRole("button", { name: "Close sessions" }));
  expect(grid.dataset.sidebar).toBe("closed");
  // Folded, not removed: the panel slides closed and leaves the tab order.
  const rail = document.querySelector<HTMLElement>(".sidebar")!;
  expect(rail.classList.contains("is-closed")).toBe(true);
  expect(rail.hasAttribute("inert")).toBe(true);
  expect(screen.queryByRole("separator", { name: "Resize session list" })).toBeNull();
  await waitFor(() => expect(calls.some((call) => call.init?.method === "PUT" && JSON.parse(String(call.init?.body)).sidebar_open === false)).toBe(true));
  fireEvent.keyDown(window, { key: "b", ctrlKey: true });
  expect(grid.dataset.sidebar).toBe("open");
  expect(screen.getByRole("button", { name: "Close sessions" }).getAttribute("aria-expanded")).toBe("true");
  expect(document.querySelector(".sidebar-backdrop")).toBeNull();
});

it("opens memory in the settings for a history task's workspace, over the task", async () => {
  const calls = boot(false);
  await screen.findByRole("heading", { name: "Review task" });
  // The sidebar has it once it is ticked there.
  expect(screen.queryByRole("button", { name: "Memory" })).toBeNull();
  fireEvent.contextMenu(screen.getByRole("button", { name: "Tools" }));
  fireEvent.click(await screen.findByRole("menuitemcheckbox", { name: "Memory" }));
  fireEvent.click(await screen.findByRole("button", { name: "Memory" }));
  expect(await screen.findByRole("tab", { name: "Memory", selected: true })).toBeTruthy();
  await waitFor(() => expect(calls.some((call) => call.path === "/api/v1/workspaces/p/memory")).toBe(true));
  expect(calls.some((call) => /\/sessions\/[^/]+\/memory/.test(call.path))).toBe(false);
  fireEvent.keyDown(screen.getByRole("dialog", { name: "Settings" }), { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("tab", { name: "Memory" })).toBeNull());
  expect(screen.getByRole("heading", { name: "Review task" })).toBeTruthy();
});

it("puts a suggestion into the message box with the cursor there, ready to send", async () => {
  boot(false, false, false, [
    { id: "u", kind: "text", role: "user", text: "Build it", turn_id: "t" },
    { id: "end", kind: "status", status: "interrupted", text: "stopped", turn_id: "t" },
  ]);
  fireEvent.click(await screen.findByRole("button", { name: "Continue" }));
  const box = screen.getByRole("textbox", { name: "Message Wright" });
  await waitFor(() => expect(document.activeElement).toBe(box));
  expect(messageText(box)).toBe("Continue");
});

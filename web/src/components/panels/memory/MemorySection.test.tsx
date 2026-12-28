import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setLocale } from "../../../i18n";
import { MemorySection } from "./MemorySection";

type Item = Record<string, unknown>;
const fact = (id: string, content: string, more: Item = {}): Item => ({
  id, content, kind: "fact", space_id: "repo:p", tier: "indexed", status: "active", sensitivity: "none",
  origin: "user_stated", revision: 1, created_at: "2026-12-01T10:00:00Z", updated_at: "2026-12-01T10:00:00Z", ...more,
});
const episode = (id: string, goal: string, more: Item = {}): Item => ({
  id, goal, status: "completed", outcome: "Done", created_at: new Date().toISOString(), links: {}, ...more,
});

let calls: Array<{ method: string; url: string; body?: Item }> = [];

type More = { changes?: Item[]; openSession?: (id: string) => void };

function show(memory: Item, { changes = [], openSession }: More = {}) {
  calls = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ method: init?.method ?? "GET", url, body: init?.body ? JSON.parse(String(init.body)) as Item : undefined });
    const answer = url.endsWith("/changes") ? changes : { facts: [], episodes: [], commitments: [], changes: [], ...memory };
    return { ok: true, statusText: "OK", json: async () => answer };
  }));
  return render(<MemorySection projectId="ws" options={[<p key="o">The options</p>]} openSession={openSession} />);
}
const sent = (method: string) => calls.filter((call) => call.method === method);

beforeEach(() => setLocale("en"));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe("facts", () => {
  it("groups them by when they are used, and filters by that and by kind", async () => {
    show({ facts: [
      fact("f-1", "Answer in Chinese.", { kind: "preference", tier: "pinned" }),
      fact("f-2", "Never delete **released** tags.", { kind: "constraint" }),
    ] });
    expect(within(await screen.findByRole("region", { name: "Always on" })).getByText("Answer in Chinese.")).toBeTruthy();
    expect(screen.getByText("Never delete released tags.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Constraint" }));
    expect(screen.queryByText("Answer in Chinese.")).toBeNull();
    expect(screen.getByRole("radio", { name: "All 1" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Constraint" }));
    fireEvent.click(screen.getByRole("radio", { name: "On demand 0" }));
    expect(screen.getByText("Nothing matches.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "What the kinds of fact mean" }));
    expect(screen.getByRole("dialog").textContent).toContain("Something that must or must not happen");
  });

  it("opens one on its own page, with its use, session and changes, and comes back to the same list", async () => {
    const openSession = vi.fn();
    show({ facts: [
      fact("f-1", "Answer in Chinese.", { kind: "preference", sensitivity: "personal", use_count: 153, session_id: "s-7" }),
      fact("f-2", "CI uses uv."),
    ] }, {
      openSession,
      changes: [{ id: 7, at: new Date().toISOString(), actor: "user", action: "update", target_id: "f-1", target_type: "fact",
        summary: "Answer in Chinese.", fields: [{ name: "tier", before: "archived", after: "indexed" }], undoable: true }],
    });
    fireEvent.change(await screen.findByRole("searchbox"), { target: { value: "chinese" } });
    const card = screen.getByText("Answer in Chinese.").closest("button") as HTMLButtonElement;
    expect(card.textContent).not.toContain("153");
    fireEvent.click(card);
    expect(screen.getByText("Used 153 times")).toBeTruthy();
    expect(screen.getByText("Personal")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Open that session" }));
    expect(openSession).toHaveBeenCalledWith("s-7");
    fireEvent.click(await screen.findByRole("button", { name: /You edited a fact/ }));
    expect(screen.getByText("On demand", { selector: ".mem-diff-old" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(sent("POST").map((call) => call.url)).toEqual(["/api/v1/workspaces/ws/memory/changes/7/revert"]));
    fireEvent.click(screen.getByRole("button", { name: "Back to the list" }));
    expect((screen.getByRole("searchbox") as HTMLInputElement).value).toBe("chinese");
    expect(screen.queryByText("CI uses uv.")).toBeNull();
  });

  it("asks to review what came from tool output and to confirm what the agent worked out", async () => {
    show({
      facts: [
        fact("f-1", "Deploy host is db.corp.internal.", { status: "quarantined", origin: "external" }),
        fact("f-2", "Production runs Python 3.10.", { origin: "agent_inferred" }),
        fact("f-3", "CI uses uv.", { origin: "agent_inferred" }),
      ],
      changes: [{ id: 1, actor: "extractor", action: "create", target_id: "f-2", target_type: "fact" }],
    });
    const review = await screen.findByRole("region", { name: "1 facts came from tool output" });
    fireEvent.click(within(review).getByRole("button", { name: "Keep" }));
    await waitFor(() => expect(sent("POST")).toHaveLength(1));
    const late = screen.getByText("Production runs Python 3.10.").closest("li") as HTMLElement;
    expect(within(late).getByText("Added afterwards")).toBeTruthy();
    expect(within(screen.getByText("CI uses uv.").closest("li") as HTMLElement).getByText("Agent inferred")).toBeTruthy();
    await waitFor(() => expect(sent("GET")).toHaveLength(2));
    fireEvent.click(within(late).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(sent("POST").map((call) => call.url)).toEqual([
      "/api/v1/workspaces/ws/memory/facts/f-1/confirm", "/api/v1/workspaces/ws/memory/facts/f-2/confirm",
    ]));
  });

  it("edits a fact in place with the revision it read", async () => {
    show({ facts: [fact("f-1", "Use uv, never pip install globally.", { revision: 2 })] });
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const editor = screen.getByLabelText("Fact") as HTMLTextAreaElement;
    expect(editor.value).toBe("Use uv, never pip install globally.");
    fireEvent.change(editor, { target: { value: "Use uv only." } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent("PATCH").map((call) => call.body)).toEqual([{ content: "Use uv only.", expected_revision: 2 }]));
  });
});

describe("episodes", () => {
  it("folds older ones, shows them in parts, and searches all of them by what they taught", async () => {
    const old = Array.from({ length: 45 }, (_, index) => episode(`ep-${index}`, `Old task ${index}`, { created_at: "2024-03-05T10:00:00Z" }));
    old[44].lessons = [{ lesson: "Add --group e2e", applies_when: "running tests/e2e_web" }];
    show({ episodes: [episode("ep-new", "Fix the login", { status: "failed", outcome: "Two **tests** still fail" }), ...old] });
    fireEvent.click(await screen.findByRole("tab", { name: /Episodes/ }));
    expect(screen.getByText("Two tests still fail")).toBeTruthy();
    expect(screen.queryByText("Old task 0")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /March 2024/ }));
    expect(screen.getAllByText(/^Old task/)).toHaveLength(20);
    fireEvent.click(screen.getByRole("button", { name: "Show 20 more" }));
    expect(screen.getAllByText(/^Old task/)).toHaveLength(40);
    fireEvent.click(screen.getByRole("radio", { name: "Unfinished" }));
    expect(screen.queryByText(/^Old task/)).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: "All" }));
    fireEvent.change(screen.getByRole("searchbox", { name: "Search all 46 episodes" }), { target: { value: "--group" } });
    fireEvent.click(screen.getByText("Old task 44"));
    expect(screen.getByText("Applies when: running tests/e2e_web")).toBeTruthy();
  });
});

describe("commitments", () => {
  it("adds one with a due date, and opens one to finish it", async () => {
    show({ commitments: [{ id: "c-1", content: "Tidy the docs", status: "open", due: "", space_id: "global", created_at: "2026-12-01T10:00:00Z" }] });
    fireEvent.click(await screen.findByRole("tab", { name: /Commitments/ }));
    fireEvent.click(await screen.findByRole("button", { name: "New commitment" }));
    fireEvent.change(screen.getByLabelText("Commitment"), { target: { value: "Rotate staging keys" } });
    fireEvent.change(screen.getByLabelText("Due date"), { target: { value: "2026-12-01" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(sent("POST").map((call) => call.body)).toEqual([{ content: "Rotate staging keys", due: "2026-12-01" }]));
    fireEvent.click(await screen.findByText("Tidy the docs"));
    fireEvent.click(screen.getByRole("button", { name: "Mark done" }));
    await waitFor(() => expect(sent("PATCH").map((call) => call.body)).toEqual([{ status: "done" }]));
  });
});

it("lists changes in a drawer and leads from one to its memory", async () => {
  show({ facts: [fact("f-1", "Use uv.")], changes: [{ id: 7, at: new Date().toISOString(), actor: "user", action: "create",
    target_id: "f-1", target_type: "fact", summary: "Use uv." }] });
  fireEvent.click(await screen.findByRole("button", { name: "Change history" }));
  const drawer = screen.getByRole("dialog", { name: "Change history" });
  fireEvent.click(within(drawer).getByRole("button", { name: /You added a fact/ }));
  fireEvent.click(within(drawer).getByRole("button", { name: "Show this memory" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByText("Not yet")).toBeTruthy();
});

it("says that memory needs a project, and still offers the options", () => {
  render(<MemorySection projectId={null} options={[<p key="o">The options</p>]} />);
  expect(screen.getByText("No project is selected.")).toBeTruthy();
  expect(screen.queryByRole("searchbox")).toBeNull();
  fireEvent.click(screen.getByRole("tab", { name: "Options" }));
  expect(screen.getByText("The options")).toBeTruthy();
});

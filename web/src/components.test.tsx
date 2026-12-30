import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { t } from "./i18n";
import { AssistantMessage, UserMessage } from "./components/cards/Messages";
import { InteractionCard } from "./components/cards/InteractionCard";
import { ToolCard, toolCardFromTimeline } from "./components/cards/ToolCard";
import { SessionRail } from "./components/session/SessionRail";
import { visibleModels } from "./components/composer/Composer";
import { emptyDraft } from "./components/composer/draft";
import { EnvironmentChoice } from "./components/composer/EnvironmentChoice";
import { sessionTitle } from "./components/session/session";
import { DiffViewer } from "./components/code/DiffViewer";
import { MarkdownContent } from "./components/code/Markdown";
import type { Work } from "./types";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("message copy buttons", () => {
  it("copies the raw Markdown of a reply and confirms it", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const reply = "## Result\n\n- **one**\n\n```py\nprint(1)\n```";
    render(<AssistantMessage text={reply} />);
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: t("web.copy_reply") })); });
    expect(writeText).toHaveBeenCalledWith(reply);
    expect(screen.getByRole("button", { name: t("web.copied") })).toBeDefined();
  });

  it("leaves narration between steps without actions of its own", () => {
    const { container } = render(<AssistantMessage text="Checking the plan tool first." narration onFork={vi.fn()} />);
    expect(container.querySelector(".msg-row.narration")).toBeTruthy();
    expect(container.querySelector(".msg-actions")).toBeNull();
  });

  it("copies a user message verbatim, including file references", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<UserMessage text="fix @src/a.ts please" />);
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: t("web.copy_message") })); });
    expect(writeText).toHaveBeenCalledWith("fix @src/a.ts please");
  });

  it("shows both ends of a long message and the rest on request", () => {
    const lines = Array.from({ length: 40 }, (_, index) => `line ${index};`);
    const { container } = render(<UserMessage text={[...lines, "why @src/a.ts?"].join("\n")} />);
    const shown = () => container.querySelector(".msg-body")!.textContent!;
    expect(shown()).toContain("line 4;");
    expect(shown()).not.toContain("line 5;");
    expect(shown()).toContain("why @src/a.ts?");
    fireEvent.click(screen.getByRole("button", { name: t("web.message_more") }));
    expect(shown()).toContain("line 20;");
    fireEvent.click(screen.getByRole("button", { name: t("web.message_less") }));
    expect(shown()).not.toContain("line 20;");
  });

  it("names attached files instead of showing what is in them", () => {
    render(<UserMessage text={"sum up\n\n[attached file a.pdf size=3 at /tmp/s/attachments/a.pdf]\n\n[attached file b.md size=4]\nsecret"} />);
    expect(screen.getByText("sum up")).toBeDefined();
    expect(screen.getByText("a.pdf")).toBeDefined();
    expect(screen.getByText("b.md")).toBeDefined();
    expect(screen.queryByText(/secret/)).toBeNull();
  });

  it("shows the pictures sent with a message, each opening in full size", () => {
    const image = { id: "att_1", filename: "shot.png", media_type: "image/png", size: 9, width: 300, height: 200 };
    render(<UserMessage text="like this" images={[image]} sessionId="s1" />);
    const picture = screen.getByRole("img", { name: "shot.png" });
    expect(picture.getAttribute("src")).toBe("/api/v1/sessions/s1/attachments/att_1/thumbnail");
    expect(picture.closest("a")?.getAttribute("href")).toBe("/api/v1/sessions/s1/attachments/att_1");
    fireEvent.error(picture);
    expect(screen.queryByRole("img", { name: "shot.png" })).toBeNull();
    expect(screen.getByText(/shot\.png/)).toBeDefined();
  });

  it("keeps the copy label when the clipboard refuses the write", async () => {
    const writeText = vi.fn().mockRejectedValue(new Error("denied"));
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<UserMessage text="hello" />);
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: t("web.copy_message") })); });
    expect(screen.getByRole("button", { name: t("web.copy_message") })).toBeDefined();
    expect(screen.queryByRole("button", { name: t("web.copied") })).toBeNull();
  });
});

describe("MarkdownContent", () => {
  it("renders headers and code block with language", () => {
    const markdown = "# Heading\n\n```python\nprint('hello')\n```\n\n**bold text**";
    render(<MarkdownContent content={markdown} />);
    expect(screen.getByText("python")).toBeDefined();
    expect(screen.getByText("print('hello')")).toBeDefined();
    expect(screen.getByRole("button", { name: "Copy code" })).toBeDefined();
  });

  it("strips scripts and javascript urls from rendered markdown", () => {
    const { container } = render(
      <MarkdownContent content={'hello <img src=x onerror="alert(1)"> [go](javascript:alert(1))'} />,
    );
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("[onerror]")).toBeNull();
    expect(container.querySelector('a[href^="javascript:"]')).toBeNull();
    expect(container.querySelector("a")?.textContent).toBe("go");
  });

  it("keeps what is already drawn when an answer grows", () => {
    const first = "# Streaming Title\n\nFirst completed paragraph.";
    const { container, rerender } = render(<MarkdownContent content={first} streaming />);
    const drawn = [...container.querySelectorAll("h1, p")];
    expect(drawn).toHaveLength(2);
    rerender(<MarkdownContent content={`${first}\n\nSecond streaming paragraph`} streaming />);
    expect([...container.querySelectorAll("h1, p")].slice(0, 2)).toEqual(drawn);
    expect(container.querySelector("h1")).toBe(drawn[0]);
    expect(screen.getByText("Second streaming paragraph")).toBeDefined();
  });

  it("resolves reference-style links across blocks", () => {
    const { container } = render(
      <MarkdownContent content={"See [the docs][docs-ref].\n\n[docs-ref]: https://example.com/docs"} />,
    );
    const anchor = container.querySelector("a");
    expect(anchor?.getAttribute("href")).toBe("https://example.com/docs");
    expect(anchor?.textContent).toBe("the docs");
  });

  it("skips re-rendering memoized AssistantMessage when props are unchanged", () => {
    const onFork = vi.fn();
    const { container, rerender } = render(<AssistantMessage text="Settled answer" onFork={onFork} />);
    const card = container.querySelector(".msg-card");
    rerender(<AssistantMessage text="Settled answer" onFork={onFork} />);
    expect(container.querySelector(".msg-card")).toBe(card);
  });
});

describe("session titles", () => {
  it("hides the interactive placeholder from recent tasks", () => {
    expect(sessionTitle({ session_id: "abcdef123", user_goal: "(interactive session)" }, t)).toBe("Session abcdef");
    expect(sessionTitle({ session_id: "abcdef123", user_goal: "Fix Redis leak" }, t)).toBe("Fix Redis leak");
  });
});

describe("visibleModels", () => {
  it("keeps the current and extra custom models in the list", () => {
    expect(visibleModels(["gpt-4o"], "local-oss", ["local-oss", "gpt-4o"])).toEqual([
      "gpt-4o",
      "local-oss",
    ]);
  });

  it("lists configured models without inventing a fallback", () => {
    expect(visibleModels(["deepseek-v4-flash", "deepseek-chat"], "deepseek-v4-flash")).toEqual([
      "deepseek-v4-flash",
      "deepseek-chat",
    ]);
  });
});

describe("draft environment", () => {
  it("offers the current checkout by default and an explicit isolated option", () => {
    render(<EnvironmentChoice sessionId="draft:project" draft={emptyDraft()} updateDraft={() => undefined} git />);
    fireEvent.click(screen.getByRole("button", { name: "Where the session works" }));
    expect(screen.getByRole("menuitemradio", { name: /This checkout/ }).getAttribute("aria-checked")).toBe("true");
    expect(screen.getByRole("menuitemradio", { name: /Isolated execution/ }).hasAttribute("disabled")).toBe(false);
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("InteractionCard", () => {
  it("shows a specific reason when the server gives one", () => {
    render(<InteractionCard sessionId="s" interaction={{
      request_id: "r0", kind: "permission", tool_name: "shell", command: "pip install x",
      reason_code: "permission.network_requested", reason: "network", choices: [],
    }} respond={() => true} />);
    expect(screen.getByText("This command requests network access")).toBeDefined();
  });

  const interaction = {
    request_id: "r1",
    kind: "permission" as const,
    tool_name: "write",
    subject: "nested/a.txt",
    reason: "needs approval",
    operation: "file_write",
    grant_summary: "Adds file root /tmp/project/nested",
    preview: "hello <script>alert(1)</script>",
    shell_note: "",
    choices: [
      { id: "allow_once", label: "Allow once", scope: "This invocation only", persistence: "No save" },
      { id: "deny", label: "Deny", scope: "No execution", persistence: "No save" },
    ],
  };

  it("puts the agent's account of a script above it, named as the agent's", () => {
    const { container } = render(<InteractionCard sessionId="s" interaction={{
      ...interaction, tool_name: "shell", operation: "shell", preview: "", command: "python3 - <<'PY'\nprint(1)\nPY",
      command_note: "Count the rows",
    }} respond={() => true} />);
    expect(container.querySelector(".approval-note")?.textContent).toBe("The agent says: Count the rows");
    expect(container.querySelector(".perm-target")?.textContent).toContain("print(1)");
  });

  it("shows the reason, grant and preview as text and ignores a second click", () => {
    const respond = vi.fn(() => new Promise<boolean>(() => undefined));
    const { container } = render(<InteractionCard sessionId="s" interaction={interaction} respond={respond} />);
    // A reason that only says "needs approval" is noise; it is not shown.
    expect(screen.queryByText(/needs approval/)).toBeNull();
    expect(screen.getByText("hello <script>alert(1)</script>")).toBeDefined();
    expect(container.querySelector("script")).toBeNull();
    const allow = screen.getByRole("button", { name: /Allow once/i });
    fireEvent.click(allow);
    fireEvent.click(allow);
    expect(respond).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Submitting…")).toBeDefined();
  });

  it("keeps the selected choice when the decision is not accepted", async () => {
    const respond = vi.fn(async () => false);
    render(<InteractionCard sessionId="s" interaction={interaction} respond={respond} />);
    fireEvent.click(screen.getByRole("button", { name: /Allow once/i }));
    expect(await screen.findByText(/Kept choice: Allow once/i)).toBeDefined();
    expect(screen.getByRole("button", { name: /Allow once/i })).toBeDefined();
  });

  it("does not dump grant scopes into a truncated summary row", () => {
    render(<InteractionCard sessionId="s" interaction={{
      ...interaction,
      risk_flags: ["recursive_delete"],
      grant_summary: "./build, ./dist",
      choices: [
        { id: "allow_once", label: "Allow once", scope: "This invocation only", persistence: "No save" },
        { id: "deny", label: "Deny", scope: "No execution", persistence: "No save" },
      ],
    }} respond={() => true} />);
    expect(screen.queryByText(/Allow once: This invocation only/)).toBeNull();
    expect(screen.getByText("Recursive deletion in workspace")).toBeDefined();
    expect(screen.getByText("Directory purge outside git tracking")).toBeDefined();
    expect(screen.queryByText("recursive_delete")).toBeNull();
  });
});

describe("ToolCard", () => {
  it("marks a failed edit as failed and hides its empty line counts", () => {
    render(<ToolCard name="edit" phase="failed" args={{ file: "src/calc.py" }} output="InputValidationError" />);
    expect(screen.getByText("failed")).toBeTruthy();
    expect(screen.queryByText("+0")).toBeNull();
  });

  it("says why an edit failed in the words of the interface", () => {
    render(toolCardFromTimeline({
      id: "e1", kind: "edit", name: "edit", call_id: "e1", phase: "failed", order: 1, arguments: { file: "a.ts", old_text: "x" },
      result: {
        ok: false, err: "old_text not found", data: { reason: "not_found" },
        display: { error: { code: "error.edit_not_found", params: {} } },
      },
    }, "s1"));
    fireEvent.click(screen.getByRole("button", { name: /edit/i }));
    expect(screen.getByText(t("error.edit_not_found"))).toBeTruthy();
    expect(screen.queryByText("old_text not found")).toBeNull();
  });

  it("says once that a command failed", () => {
    const { container } = render(<ToolCard name="shell" phase="failed" args={{ command: "npm test" }}
      output={"Command exited with code 2\nno tests found"} data={{ exit_code: 2 }} />);
    expect(container.textContent).not.toContain("Command exited");
    expect(container.textContent!.split(t("web.exit_code", { code: 2 }))).toHaveLength(2);
    expect(screen.getByText("no tests found")).toBeDefined();
  });

  it("does not add a failed label beside a shell exit code", () => {
    render(<ToolCard name="shell" phase="failed" args={{ command: "false" }} data={{ exit_code: 1 }} />);
    expect(screen.getByText(t("web.exit_code", { code: 1 }))).toBeTruthy();
    expect(screen.queryByText("failed")).toBeNull();
  });
});

describe("ToolCard states", () => {
  it("says a command went to the background instead of how long starting it took", () => {
    render(<ToolCard name="shell" phase="succeeded" args={{ command: "npm run dev" }} duration={449}
      result={{ command_id: "cmd_1", output: "" }} />);
    expect(screen.getByText("Moved to background")).toBeTruthy();
    expect(screen.queryByText("449ms")).toBeNull();
  });
  it("gives the time of a command that ended, also when its output has more pages", () => {
    render(<ToolCard name="shell" phase="succeeded" args={{ command: "npm test" }} duration={449}
      result={{ command_id: "cmd_1", returncode: 0, output: "" }} />);
    expect(screen.queryByText("Moved to background")).toBeNull();
    expect(screen.getByText("449ms")).toBeTruthy();
  });

  it("shows the errors an edit caused below its diff", () => {
    const data = { file: "a.py", new_errors: ["b.py:1:15 \"add\" is unknown (rule)"], more_new_errors: 2 };
    render(<ToolCard name="edit" phase="succeeded" args={{ file: "a.py" }} data={data} callId="edit1"
      display={{ diff: "@@ -1 +1 @@\n-a\n+b", additions: 1, deletions: 1 }} />);
    fireEvent.click(screen.getByRole("button", { name: /a\.py/ }));
    expect(screen.getByRole("status").textContent).toContain("Errors this edit caused (3)");
    expect(screen.getByRole("status").textContent).toContain("b.py:1:15");
  });

  it("labels a denied call without expanding it", () => {
    render(<ToolCard name="shell" phase="failed" args={{ command: "rm a" }} data={{ permission: { decision: "deny" } }} output="Permission denied" />);
    expect(screen.getByText(/Denied/)).toBeTruthy();
    expect(screen.queryByText("failed")).toBeNull();
    expect(screen.queryByText("Permission denied")).toBeNull();
  });

  it("collapses a finished call like a reload would, unless the person toggled it", () => {
    const card = (phase: string) => <ToolCard name="read" phase={phase} output="file body" />;
    const { rerender } = render(card("running"));
    expect(screen.getByText("file body")).toBeTruthy();
    rerender(card("succeeded"));
    expect(screen.queryByText("file body")).toBeNull();
    fireEvent.click(screen.getByRole("button"));
    rerender(card("succeeded"));
    expect(screen.getByText("file body")).toBeTruthy();
  });

  it("lists directory entries instead of tree-prefixing the raw JSON", () => {
    const data = { directory: ".", truncated: false, entries: [
      { name: "src", path: "src", type: "directory", size: null },
      { name: "README.md", path: "README.md", type: "file", size: 2048 },
    ] };
    render(<ToolCard name="ls" phase="succeeded" data={data} output={JSON.stringify(data, null, 2)} />);
    fireEvent.click(screen.getByRole("button"));
    const entries = [...document.querySelectorAll(".dir-entry")].map((entry) => entry.textContent);
    expect(entries).toEqual(["src/", "README.md2.0 KB"]);
    expect(document.querySelector(".term-body")).toBeNull();
  });

    it("shows what a language server says about a symbol", () => {
    const data = { matches: [{ path: "a.py", line: 3, column: 1, text: "save(x)" }] };
    const { unmount } = render(<ToolCard name="code_lookup" phase="succeeded" args={{ action: "references", file: "b.py", symbol: "save" }} data={data} />);
    expect(screen.getByText("Lookup")).toBeTruthy();
    expect(screen.getByText("save")).toBeTruthy();
    fireEvent.click(screen.getByRole("button"));
    expect(document.querySelector(".search-results mark")?.textContent).toBe("save");
    unmount();
    render(<ToolCard name="code_lookup" phase="succeeded" args={{ action: "outline", file: "b.py" }} data={{ symbols: ["1: class A", "2: method A.run"] }} />);
    fireEvent.click(screen.getByRole("button"));
    expect(document.body.textContent).toContain("2: method A.run");
  });

  it("lists files with their number of matching lines", () => {
    const data = { matches: [{ path: "a.py", count: 4 }, { path: "b.py", count: 1 }], truncated: false };
    render(<ToolCard name="grep" phase="succeeded" args={{ pattern: "x", files_only: true }} data={data} />);
    expect(screen.getByText("5 matches in 2 files")).toBeTruthy();
    fireEvent.click(screen.getByRole("button"));
    expect([...document.querySelectorAll(".search-hit-line")].map((node) => node.textContent)).toEqual(["×4", "×1"]);
  });

  it("lists search hits with their file and marks the pattern", () => {
    const data = { matches: [
      { path: "a.py", line: 3, column: 1, text: "raise HostBusy()" },
      { path: "a.py", line: 9, column: 5, text: "except HostBusy:" },
      { path: "b.py", line: 1, column: 1, text: "from a import HostBusy" },
    ], truncated: false };
    render(<ToolCard name="grep" phase="succeeded" args={{ pattern: "Host[A-Z]\\w+" }} data={data} />);
    expect(screen.getByText("3 matches in 2 files")).toBeTruthy();
    fireEvent.click(screen.getByRole("button"));
    expect([...document.querySelectorAll(".search-hit-path")].map((node) => node.textContent)).toEqual(["a.py", "a.py", "b.py"]);
    expect([...document.querySelectorAll(".search-results mark")].map((node) => node.textContent)).toEqual(["HostBusy", "HostBusy", "HostBusy"]);
  });

  it("lists web_search hits as title, url and snippet instead of a memory count", () => {
    const data = { results: [
      { title: "DDD aggregates", url: "https://example.com/ddd", snippet: "An aggregate has one root." },
      { title: "Deno 2", url: "https://deno.com/blog/v2", snippet: "Deno 2 is compatible with npm." },
    ] };
    render(<ToolCard name="web_search" phase="succeeded" args={{ query: "Domain-Driven Design" }} data={data} output={JSON.stringify(data)} />);
    expect(screen.getByText("2 results")).toBeTruthy();
    expect(screen.getByText("Domain-Driven Design")).toBeTruthy();
    fireEvent.click(screen.getByRole("button"));
    expect(screen.queryByText("2 memories")).toBeNull();
    const titles = [...document.querySelectorAll(".web-hit-title")].map((node) => node.textContent);
    expect(titles).toEqual(["DDD aggregates", "Deno 2"]);
    expect(screen.getByRole("link", { name: "DDD aggregates" }).getAttribute("href")).toBe("https://example.com/ddd");
    expect(screen.getByText("An aggregate has one root.")).toBeTruthy();
  });

  it("shows read file content with a line-number gutter", () => {
    render(<ToolCard name="read" phase="succeeded" args={{ path: "a.py" }} data={{ content: "10|def f():\n11|    return 1\n" }} />);
    fireEvent.click(screen.getByRole("button"));
    expect([...document.querySelectorAll(".cv-num")].map((node) => node.textContent)).toEqual(["10", "11"]);
    expect(screen.getByText("def f():")).toBeTruthy();
  });

  it("puts the shell command above its output", () => {
    render(<ToolCard name="shell" phase="running" args={{ command: "pytest -q" }} output="collecting" />);
    expect(document.querySelector(".tool-card-body .term-cmd")?.textContent).toBe("$ pytest -q");
  });

  it("shows what a search looked for and a quiet success for exit 0", () => {
    render(<>
      <ToolCard name="grep" phase="succeeded" args={{ pattern: "host_busy", path: "src/wright" }} output="hit" />
      <ToolCard name="shell" phase="succeeded" args={{ command: "true" }} data={{ exit_code: 0 }} />
    </>);
    expect(screen.getByText("host_busy")).toBeTruthy();
    // Success is the default; only failures earn a label.
    expect(screen.queryByText("Exit 0")).toBeNull();
    expect(document.querySelectorAll(".step-icon.failed")).toHaveLength(0);
  });

  it("hides line counts until an edit has been applied", () => {
    render(<ToolCard name="edit" phase="awaiting_approval" args={{ file: "a.py" }} />);
    expect(screen.queryByText("+0")).toBeNull();
  });
});

describe("SessionRail", () => {
  // Relative times and date groups depend on the clock: run at midday so "90 minutes ago" is still today.
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 5, 15, 12, 0, 0));
  });
  afterEach(() => { vi.useRealTimers(); });

  const rail = (workspaces: { project_id: string; name: string; selected?: boolean }[]) => <SessionRail
    sessions={[
      { session_id: "a", user_goal: "Listed task", project_id: "one", active: true, status: "idle", agent_status: "completed" },
      { session_id: "b", user_goal: "Other project task", project_id: "gone", active: true, status: "idle", agent_status: "completed" },
    ]}
    selected={null} onSelect={vi.fn()} onCreate={vi.fn()} open workspaces={workspaces}
  />;

  it("lists an open session once and keeps sessions without a workspace row", () => {
    render(rail([{ project_id: "one", name: "One", selected: true }]));
    expect(screen.getAllByRole("button", { name: /Listed task/ })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: /Other project task/ })).toHaveLength(1);
  });

  it("calls a session whose turn Wright's exit cut off interrupted, not failed", () => {
    const { container } = render(<SessionRail
      sessions={[{ session_id: "cut", user_goal: "Cut off", active: false, status: "closed", agent_status: "interrupted" }]}
      selected={null} onSelect={vi.fn()} onCreate={vi.fn()} open
    />);
    expect(screen.getByRole("button", { name: /Cut off/ }).textContent).toContain("Interrupted");
    expect(container.querySelector(".error, .fail")).toBeNull();
  });

  const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

  it("orders open and closed sessions together by recency and marks only live or failed ones", () => {
    const { container } = render(<SessionRail
      sessions={[
        { session_id: "old-open", user_goal: "Old open", status: "idle", active: true, execution: "idle", agent_status: "completed", talked_at: ago(90) },
        { session_id: "new-closed", user_goal: "New closed", active: false, status: "closed", agent_status: "completed", talked_at: ago(5) },
        { session_id: "running", user_goal: "Running now", status: "running", active: true, execution: "running", talked_at: ago(30) },
        { session_id: "broken", user_goal: "Broken", active: false, status: "closed", agent_status: "failed", talked_at: ago(60) },
      ]}
      selected={null} onSelect={vi.fn()} onCreate={vi.fn()} open
    />);
    const titles = [...container.querySelectorAll(".session-title")].map((node) => node.textContent);
    expect(titles).toEqual(["New closed", "Running now", "Broken", "Old open"]);
    expect(screen.getByRole("button", { name: /Old open/ }).textContent).toContain("1 hr ago");
    expect(container.querySelectorAll(".status-dot")).toHaveLength(1);
    expect(container.querySelector(".status-dot.running")).toBeTruthy();
    expect(container.querySelectorAll(".recent-mark.fail")).toHaveLength(1);
  });

  it("groups sessions under date headings, whole when only a few are left over", () => {
    const days = (count: number) => {
      const date = new Date();
      date.setDate(date.getDate() - count);
      return date.toISOString();
    };
    const sessions = [
      { session_id: "t", user_goal: "Today task", status: "closed", active: false, talked_at: ago(1) },
      { session_id: "y", user_goal: "Yesterday task", status: "closed", active: false, talked_at: days(1) },
      { session_id: "o", user_goal: "Old task", status: "closed", active: false, talked_at: days(90) },
      ...Array.from({ length: 7 }, (_, index) => ({ session_id: `s${index}`, user_goal: `Task ${index}`, status: "closed", active: false, talked_at: ago(index + 2) })),
    ];
    const { container } = render(
      <SessionRail sessions={sessions} selected={null} onSelect={vi.fn()} onCreate={vi.fn()} open />,
    );
    expect([...container.querySelectorAll(".sb-group")].map((node) => node.textContent)).toEqual(["Today", "Last 7 days", "Earlier"]);
    expect(within(screen.getByRole("region", { name: "Today" })).getAllByRole("button", { name: /task|Task/ })).toHaveLength(8);
    expect(screen.getByRole("button", { name: /Yesterday task/ }).textContent).toBe("Yesterday taskYesterday");
    expect(screen.getByRole("button", { name: /Task 3/ }).textContent).toContain("5 min ago");
    expect(screen.getByRole("button", { name: /Old task/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Show all/ })).toBeNull();
  });

  it("lists the newest six of a long group, the open one, and the rest on request", () => {
    const sessions = Array.from({ length: 12 }, (_, index) => (
      { session_id: `s${index}`, user_goal: `Task ${index}.`, status: "closed", active: false, talked_at: ago(index + 1) }));
    const { container } = render(<SessionRail sessions={sessions} selected="s11" onSelect={vi.fn()} onCreate={vi.fn()} open />);
    const rows = () => screen.getAllByRole("button", { name: /^Task \d+\./ }).map((node) => /\d+/.exec(node.textContent ?? "")?.[0]);
    const peek = () => container.querySelector(".sb-peek");
    expect(rows()).toEqual(["0", "1", "2", "3", "4", "5", "11"]);
    expect(peek()?.textContent).toContain("Task 6.");
    fireEvent.click(screen.getByRole("button", { name: "All 12" }));
    expect(rows()).toHaveLength(12);
    fireEvent.click(screen.getByRole("button", { name: "Latest 6" }));
    expect(rows()).toHaveLength(7);
    fireEvent.click(peek()!.querySelector(":scope > button")!);
    expect(rows()).toHaveLength(12);
    expect(peek()).toBeNull();
  });

  it("folds a group and remembers it, but keeps the open session and the working ones in sight", () => {
    const session = (id: string, more = {}) => (
      { session_id: id, user_goal: `Task ${id}`, status: "closed", active: false, talked_at: ago(1), ...more });
    const sessions = [session("a"), session("b"), session("c", { active: true, execution: "running" })];
    const list = () => <SessionRail sessions={sessions} selected="b" onSelect={vi.fn()} onCreate={vi.fn()} open />;
    const { unmount } = render(list());
    fireEvent.click(screen.getByRole("button", { name: "Today" }));
    unmount();
    render(list());
    const head = screen.getByRole("button", { name: /^Today/ });
    expect(head.getAttribute("aria-expanded")).toBe("false");
    expect(head.textContent).toBe("Today3");
    expect(screen.queryByRole("button", { name: /Task a/ })).toBeNull();
    expect(screen.getByRole("button", { name: /Task b/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Task c/ })).toBeTruthy();
    fireEvent.click(head);
    expect(screen.getByRole("button", { name: /Task a/ })).toBeTruthy();
  });

  it("says on a card beside a row what the row leaves out, once the pointer rests there", () => {
    const now = Date.now();
    vi.useRealTimers();
    vi.useFakeTimers({ now });
    try {
      const work = { id: "weekly", name: "Weekly report", icon: "pen", color: "blue" } as Work;
      const { container } = render(<SessionRail selected={null} onSelect={vi.fn()} onCreate={vi.fn()} open
        workOf={(session) => (session.work === work.id ? work : undefined)} sessions={[
          { session_id: "l", user_goal: "Local task", status: "closed", active: false, talked_at: ago(5), git_branch: "fix/token" },
          { session_id: "w", user_goal: "Worktree task", status: "closed", active: false, talked_at: ago(6),
            environment: "worktree", branch_name: "wright/w", git_branch: "main", work: work.id },
        ]} />);
      const local = screen.getByRole("button", { name: /Local task/ });
      const other = screen.getByRole("button", { name: /Worktree task/ });
      expect(local.textContent).toBe("Local task5 min ago");
      expect(container.querySelectorAll(".s-side .work-icon")).toHaveLength(1);
      fireEvent.pointerOver(local);
      expect(screen.queryByRole("tooltip")).toBeNull();
      act(() => { vi.advanceTimersByTime(600); });
      expect(screen.getByRole("tooltip").textContent).toContain("Local taskfix/token");
      fireEvent.pointerOver(other);
      expect(screen.getByRole("tooltip").textContent).toContain("Worktree taskwright/wown worktreeWeekly report");
      fireEvent.pointerDown(other);
      expect(screen.queryByRole("tooltip")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("says which sessions run in another Wright", () => {
    render(<SessionRail selected={null} onSelect={vi.fn()} onCreate={vi.fn()} open sessions={[
      { session_id: "t", user_goal: "Terminal task", status: "idle", active: true, execution: "idle", talked_at: ago(5),
        running_in: { interface: "tui", pid: 12 } },
      { session_id: "o", user_goal: "Own task", status: "idle", active: true, execution: "idle", talked_at: ago(5) },
    ]} />);
    const row = screen.getByRole("button", { name: /Terminal task/ });
    expect(row.textContent).toBe("Terminal taskOpen elsewhere");
    expect(screen.getByRole("button", { name: /Own task/ }).textContent).not.toContain("elsewhere");
  });

  it("lists only the current project and switches projects from the menu at the top", () => {
    const onSelectWorkspace = vi.fn();
    const onRegisterWorkspace = vi.fn();
    const { container } = render(<SessionRail
      sessions={[
        { session_id: "a", user_goal: "One task", project_id: "one", status: "closed", active: false, talked_at: ago(1) },
        { session_id: "b", user_goal: "Two task", project_id: "two", status: "running", active: true, execution: "running", talked_at: ago(2) },
      ]}
      selected={null} onSelect={vi.fn()} onCreate={vi.fn()} open
      workspaces={[{ project_id: "one", name: "One", root: "/code/one", selected: true }, { project_id: "two", name: "Two", root: "/code/two" }]}
      onSelectWorkspace={onSelectWorkspace} onRegisterWorkspace={onRegisterWorkspace}
    />);
    expect(screen.getByRole("button", { name: /One task/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Two task/ })).toBeNull();
    expect(container.querySelector(".ws-elsewhere")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Switch project: One" }));
    expect(screen.getByRole("menuitemradio", { name: /One/ }).getAttribute("aria-checked")).toBe("true");
    expect(screen.getByRole("menuitemradio", { name: /Two/ }).textContent).toContain("1 working");
    fireEvent.click(screen.getByRole("menuitemradio", { name: /Two/ }));
    expect(onSelectWorkspace).toHaveBeenCalledWith("two");
    fireEvent.click(screen.getByRole("button", { name: "Switch project: One" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Add project…" }));
    expect(onRegisterWorkspace).toHaveBeenCalledOnce();
  });
});

describe("DiffViewer", () => {
  it("renders diff additions, deletions, and stats", () => {
    const patch = `--- a/file.py
+++ b/file.py
@@ -1,3 +1,3 @@
 line 1
-deleted line
+added line
 line 3`;
    render(<DiffViewer patch={patch} filename="file.py" />);
    expect(screen.getByText("file.py")).toBeDefined();
    expect(screen.getByText("+1")).toBeDefined();
    expect(screen.getByText("-1")).toBeDefined();
    expect(screen.getByText("added line")).toBeDefined();
    expect(screen.getByText("deleted line")).toBeDefined();
  });

  it("hides patch meta and the header when embedded in Changes", () => {
    const patch = `diff --git a/file.py b/file.py
index 111..222 100644
--- a/file.py
+++ b/file.py
@@ -1 +1 @@
-old
+new`;
    render(<DiffViewer patch={patch} filename="file.py" embedded />);
    expect(screen.queryByText("file.py")).toBeNull();
    expect(screen.queryByText("Copy patch")).toBeNull();
    expect(screen.queryByText(/diff --git/)).toBeNull();
    expect(screen.queryByText(/index /)).toBeNull();
    expect(screen.getByText("new")).toBeDefined();
  });
});

import { within, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import { OpenFileContext } from "../code/openFile";
import { setLocale } from "../../i18n";
import type { ViewState } from "../../types";
import { Inspector } from "./Inspector";
import { documentText, fromDocument } from "./MarkdownFile";
import { openPanel } from "../../testing/inspectorPanel";

// Each test gets its own session id: expanded folders are remembered per session.
let sid = "a";
const view = (): ViewState => ({
  stream_id: "s", last_seq: 0, seen: [], connection: "connected",
  session: { session_id: sid, status: "idle", active: true, execution_root: "/project" },
  history: [], active_turn: null, plan: {}, pending_interactions: [], notices: [], queued_commands: [], queue_depth: 0,
  usage: { prompt_tokens: null, completion_tokens: null, total_tokens: null, request_prompt_tokens: null,
    request_completion_tokens: null, request_total_tokens: null, context_tokens: null, context_limit: null },
});
const inspector = (state: ViewState) => <Inspector state={state} sessionId={state.session.session_id} open
  close={() => undefined} />;
const entry = (name: string, kind = "file", path = name) => ({ name, path, kind, size: kind === "file" ? 3 : null });

beforeEach(() => {
  sid = `s-${Math.random()}`;
  setLocale("en");
  localStorage.clear();
  vi.spyOn(api, "changes").mockResolvedValue({ changes: [{ path: "src/a.ts", status: "M" }], baseline: "HEAD", local_warning: false });
  vi.spyOn(api, "review").mockResolvedValue({ changes: [] });
  vi.spyOn(api, "patch").mockResolvedValue({ path: "src/a.ts", patch: "", truncated: false, binary: false } as never);
  vi.spyOn(api, "tree").mockImplementation(async (_id, path = "") => {
    if (path === "") return { path: "", entries: [entry("src", "dir", "src"), entry(".mypy_cache", "dir", ".mypy_cache"), entry("README.md"), entry(".env"), entry(".gitignore")] };
    if (path === "src") return { path: "src", entries: [entry("a.ts", "file", "src/a.ts"), entry("lib", "dir", "src/lib")] };
    if (path === "src/lib") return { path: "src/lib", entries: [entry("deep.ts", "file", "src/lib/deep.ts")] };
    return { path, entries: [] };
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); localStorage.clear(); setLocale("en"); });

const openFiles = async (state = view()) => {
  render(inspector(state));
  openPanel("files");
  await screen.findByRole("treeitem", { name: /README.md/ });
};

describe("A document of the project", () => {
  it("finds what it names beside itself first", () => {
    expect(fromDocument("docs/zh/guide.md", "../images/a.png")).toBe("./docs/images/a.png");
    expect(fromDocument("README.md", "./docs/a.md")).toBe("./docs/a.md");
    expect(fromDocument("README.md", "../other/a.md")).toBeNull();
  });

  it("draws its pictures and opens its links in the panel", async () => {
    vi.spyOn(api, "file").mockResolvedValue({
      path: "README.md", binary: false,
      content: "![Chart](docs/chart.png)\n\n<p><img src=\"docs/logo.png\" alt=\"Logo\" width=\"80\"></p>\n\n[Guide](docs/guide.md)",
    });
    const resolve = vi.spyOn(api, "resolveFiles").mockImplementation(async (_id, candidates) => ({
      resolved: Object.fromEntries(candidates.map((name) => [name, name.replace(/^\.\//, "")])),
    }));
    const openFile = vi.fn();
    render(<OpenFileContext.Provider value={openFile}>{inspector(view())}</OpenFileContext.Provider>);
    openPanel("files");
    fireEvent.click(await screen.findByRole("treeitem", { name: /README.md/ }));
    await waitFor(() => expect(screen.getByRole("img", { name: "Chart" }).getAttribute("src")).toContain("docs%2Fchart.png"));
    const logo = screen.getByRole("img", { name: "Logo" });
    expect(logo.getAttribute("src")).toContain("docs%2Flogo.png");
    expect(logo.getAttribute("width")).toBe("80");
    fireEvent.click(screen.getByText("Guide"));
    expect(openFile).toHaveBeenCalledWith("docs/guide.md", undefined);
    expect(resolve).toHaveBeenCalled();
  });
});

describe("Files used in this session", () => {
  const used = () => {
    const state = view(); state.accessed_files = [
      { path: ".", access: "list", tools: { ls: 1 }, last_calls: { ls: "call-ls" } },
      { path: "src", access: "read", tools: { grep: 1 }, last_calls: { grep: "call-grep" } },
      { path: "README.md", access: "read", tools: { read_file: 2 }, call_id: "call-read", last_calls: { read_file: "call-read" } },
      { path: "src/a.ts", access: "write", tools: { read_file: 1, edit_file: 1 }, last_calls: { edit_file: "call-edit", read_file: "call-read-late" } },
    ];
    return state;
  };
  const sessionView = () => fireEvent.click(screen.getByRole("radio", { name: "This session 3" }));
  const sessionRows = () => [...screen.getByRole("region", { name: "Used in this session" }).querySelectorAll<HTMLElement>(".lr")];
  const pathButton = (text: string) => sessionRows().map((row) => row.querySelector<HTMLButtonElement>(".files-session-path")!).find((button) => button.textContent === text)!;

  it("keeps the tree first and switches to the used files from the header", async () => {
    await openFiles(used());
    expect(screen.queryByRole("region", { name: "Used in this session" })).toBeNull();
    expect(screen.getByRole("radio", { name: "All files" }).getAttribute("aria-checked")).toBe("true");
    sessionView();
    expect(screen.queryByRole("tree")).toBeNull();
    const rows = sessionRows();
    // A bare listing of the project root is not work worth a row.
    expect(rows.map((row) => row.querySelector(".files-session-path")?.textContent)).toEqual(["src/a.ts", "README.md", "src/"]);
    expect(rows[0].querySelector(".badge.M")).toBeTruthy();
    expect(rows[0].querySelector(".muted")?.textContent).toBe("read_file · edit_file");
    expect(rows[1].querySelector(".muted")?.textContent).toBe("read_file ×2");
    fireEvent.click(screen.getByRole("radio", { name: "All files" }));
    expect(screen.getByRole("tree")).toBeTruthy();
  });

  it("counts only real work on the Files card", async () => {
    render(inspector(used()));
    expect(screen.getByRole("button", { name: /^Files\s*3 used/ })).toBeTruthy();
  });

  it("jumps to the call that changed the file, not a later read", async () => {
    const showCall = vi.fn();
    render(<Inspector state={used()} sessionId={sid} open close={() => undefined} showCall={showCall} />);
    openPanel("files");
    await screen.findByRole("treeitem", { name: /README.md/ });
    sessionView();
    // Each tool that used the file jumps to its own latest call.
    const jumps = screen.getByRole("group", { name: "Jump to this call: src/a.ts" });
    expect(jumps.textContent).toBe("read_file·edit_file");
    fireEvent.click(within(jumps).getByRole("button", { name: "edit_file" }));
    expect(showCall).toHaveBeenCalledWith("call-edit");
  });

  it("opens a used file and offers the conversation jump from its preview", async () => {
    const showCall = vi.fn();
    vi.spyOn(api, "file").mockResolvedValue({ path: "README.md", content: "hello", binary: false });
    render(<Inspector state={used()} sessionId={sid} open close={() => undefined} showCall={showCall} />);
    openPanel("files");
    await screen.findByRole("treeitem", { name: /README.md/ });
    sessionView();
    fireEvent.click(pathButton("README.md"));
    expect(await screen.findByText("hello")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "More for this file" }));
    fireEvent.click(screen.getByRole("menuitem", { name: /Jump to this call/ }));
    expect(showCall).toHaveBeenCalledWith("call-read");
  });

  it("opens a used folder in the tree instead of previewing it", async () => {
    await openFiles(used());
    sessionView();
    fireEvent.click(pathButton("src/"));
    expect(await screen.findByRole("treeitem", { name: /a.ts/ })).toBeTruthy();
    expect(screen.getByRole("radio", { name: "All files" }).getAttribute("aria-checked")).toBe("true");
    expect(screen.queryByRole("region", { name: "Content preview" })).toBeNull();
  });

  it("highlights the tree row after reveal in tree", async () => {
    await openFiles(used());
    sessionView();
    fireEvent.click(screen.getByRole("button", { name: "Reveal in tree: README.md" }));
    const row = await screen.findByRole("treeitem", { name: /README.md/ });
    expect(row.dataset.reveal).toBe("on");
  });
});

describe("Files panel", () => {
  it("hides cache folders until the user asks to show them", async () => {
    await openFiles();
    expect(screen.queryByRole("treeitem", { name: /\.mypy_cache/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show cache folders" }));
    expect(await screen.findByRole("treeitem", { name: /\.mypy_cache/ })).toBeTruthy();
    expect(localStorage.getItem("wright.files.showCache")).toBe("1");
  });

  it("shows git status letters on changed files in the tree", async () => {
    await openFiles();
    fireEvent.click(screen.getByRole("treeitem", { name: /src/ }));
    const row = await screen.findByRole("treeitem", { name: /a.ts/ });
    expect(row.classList.contains("mod")).toBe(true);
    expect(row.querySelector(".st")?.textContent).toBe("M");
  });

  it("marks a used file with the in-context dot after merging absolute and relative paths", async () => {
    const state = view(); state.accessed_files = [
      { path: "/project/src/a.ts", access: "write", tools: { edit_file: 1 } },
      { path: "src/a.ts", access: "read", tools: { read_file: 2 } },
    ];
    await openFiles(state);
    fireEvent.click(screen.getByRole("treeitem", { name: /src/ }));
    const row = await screen.findByRole("treeitem", { name: /a.ts/ });
    expect(row.querySelector(".incontext")).toBeTruthy();
    expect(screen.getAllByRole("treeitem", { name: /a.ts/ })).toHaveLength(1);
  });

  it("moves focus through the tree with arrow keys", async () => {
    await openFiles();
    const src = screen.getByRole("treeitem", { name: /src/ });
    src.focus();
    fireEvent.keyDown(src, { key: "ArrowRight" });
    expect(await screen.findByRole("treeitem", { name: /lib/ })).toBeTruthy();
    fireEvent.keyDown(src, { key: "ArrowRight" });
    // Folders sort first, so the first child of src is lib.
    expect(document.activeElement?.textContent).toMatch(/lib/);
    fireEvent.keyDown(document.activeElement as HTMLElement, { key: "ArrowLeft" });
    expect(document.activeElement).toBe(src);
  });

  it("keeps the tree beside an open file and closes only the file", async () => {
    vi.spyOn(api, "file").mockResolvedValue({ path: "src/a.ts", content: "one", binary: false });
    await openFiles();
    fireEvent.click(screen.getByRole("treeitem", { name: /src/ }));
    fireEvent.click(await screen.findByRole("treeitem", { name: /a.ts/ }));
    await screen.findByText("one");
    // The tree stays in view, marking the open file, with a resize bar between them.
    const row = screen.getByRole("treeitem", { name: /a.ts/ });
    expect(row.getAttribute("aria-current")).toBe("true");
    expect(screen.getByRole("separator", { name: "Resize the file tree" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Close file" }));
    expect(screen.queryByText("one")).toBeNull();
    expect(screen.queryByRole("separator", { name: "Resize the file tree" })).toBeNull();
    expect(screen.getByRole("treeitem", { name: /a.ts/ }).getAttribute("aria-current")).toBeNull();
  });

  it("switches wrapping in the file view and remembers it", async () => {
    vi.spyOn(api, "file").mockResolvedValue({ path: "src/a.ts", content: "one", binary: false });
    await openFiles();
    fireEvent.click(screen.getByRole("treeitem", { name: /src/ }));
    fireEvent.click(await screen.findByRole("treeitem", { name: /a.ts/ }));
    await screen.findByText("one");
    const wrap = screen.getByRole("button", { name: "Wrap long lines" });
    expect(wrap.getAttribute("aria-pressed")).toBe("false");
    expect(document.querySelector(".files-preview .cv")?.classList.contains("cv-wrap")).toBe(false);
    fireEvent.click(wrap);
    expect(wrap.getAttribute("aria-pressed")).toBe("true");
    expect(document.querySelector(".files-preview .cv")?.classList.contains("cv-wrap")).toBe(true);
    expect(localStorage.getItem("wright.files.wrap")).toBe("1");
  });

  it("resizes the tree from the keyboard and remembers the size", async () => {
    vi.spyOn(api, "file").mockResolvedValue({ path: "src/a.ts", content: "one", binary: false });
    await openFiles();
    fireEvent.click(screen.getByRole("treeitem", { name: /src/ }));
    fireEvent.click(await screen.findByRole("treeitem", { name: /a.ts/ }));
    const grip = await screen.findByRole("separator", { name: "Resize the file tree" });
    const before = Number(grip.getAttribute("aria-valuenow"));
    fireEvent.keyDown(grip, { key: "ArrowRight" });
    expect(Number(grip.getAttribute("aria-valuenow"))).toBe(before + 16);
    expect(localStorage.getItem("wright.files.split.side")).toBe(String(before + 16));
  });

  it("cites the open file into the composer", async () => {
    const onReference = vi.fn();
    vi.spyOn(api, "file").mockResolvedValue({ path: "src/a.ts", content: "one", binary: false });
    render(<Inspector state={view()} sessionId={sid} open close={() => undefined} onReference={onReference} />);
    openPanel("files");
    fireEvent.click(await screen.findByRole("treeitem", { name: /src/ }));
    fireEvent.click(await screen.findByRole("treeitem", { name: /a.ts/ }));
    await screen.findByText("one");
    expect(document.querySelector(".crumb-path")?.textContent).toBe("src/a.ts");
    expect(document.querySelector(".files-preview-head .badge")?.textContent).toBe("M");
    const cite = screen.getByRole("button", { name: "Add this file to your message" });
    expect(cite).toHaveProperty("title", "Add this file to your message");
    fireEvent.click(cite);
    expect(onReference).toHaveBeenCalledWith("src/a.ts");
  });
});

describe("Files panel readability", () => {
  it("counts the working-tree changes inside a collapsed folder", async () => {
    vi.spyOn(api, "changes").mockResolvedValue({ changes: [
      { path: "src/a.ts", status: "M" }, { path: "src/lib/deep.ts", status: "M" },
    ], baseline: "HEAD", local_warning: false });
    await openFiles();
    const src = screen.getByRole("treeitem", { name: /src/ });
    await waitFor(() => expect(src.querySelector(".files-dir-count")?.textContent).toBe("2"));
    expect(src.classList.contains("has-changes")).toBe(true);
  });

  it("fades entries git ignores", async () => {
    vi.spyOn(api, "tree").mockResolvedValue({ path: "", entries: [
      { ...entry("README.md") }, { ...entry(".env"), ignored: true }, { ...entry("log", "dir", "log"), ignored: true },
    ] });
    await openFiles();
    expect(screen.getByRole("treeitem", { name: /^\.env/ }).classList.contains("files-ignored")).toBe(true);
    expect(screen.getByRole("treeitem", { name: /log/ }).classList.contains("files-ignored")).toBe(true);
    expect(screen.getByRole("treeitem", { name: /README.md/ }).classList.contains("files-ignored")).toBe(false);
  });

  it("tells a read apart from an edit in the session mark", async () => {
    const state = view(); state.accessed_files = [
      { path: "README.md", access: "read", tools: { read_file: 1 } },
      { path: ".env", access: "write", tools: { edit_file: 1 } },
    ];
    await openFiles(state);
    const read = screen.getByRole("treeitem", { name: /README.md/ }).querySelector(".incontext");
    const edit = screen.getByRole("treeitem", { name: /^\.env/ }).querySelector(".incontext");
    expect(read?.classList.contains("read")).toBe(true);
    expect(read?.getAttribute("title")).toBe("Read in this session");
    expect(edit?.classList.contains("modified")).toBe(true);
    expect(edit?.getAttribute("title")).toBe("Edited in this session");
  });

  it("counts the working-tree changes in the header and opens them", async () => {
    vi.spyOn(api, "changes").mockResolvedValue({ changes: [
      { path: "src/a.ts", status: "M" }, { path: "README.md", status: "M" },
    ], baseline: "HEAD", local_warning: false });
    await openFiles();
    const summary = await waitFor(() => {
      const found = document.querySelector<HTMLButtonElement>(".files-change-summary");
      expect(found).toBeTruthy();
      return found!;
    });
    expect(summary.textContent).toBe("2 changed");
    fireEvent.click(summary);
    expect(await screen.findByRole("tab", { name: /^Changes/, selected: true })).toBeTruthy();
  });

  it("leaves the header without a summary when nothing changed", async () => {
    vi.spyOn(api, "changes").mockResolvedValue({ changes: [], baseline: "HEAD", local_warning: false });
    await openFiles();
    expect(document.querySelector(".files-change-summary")).toBeNull();
    expect(document.querySelector(".files-count-label")).toBeNull();
  });

  it("marks tree rows that were used in this session", async () => {
    const state = view(); state.accessed_files = [{ path: "README.md", access: "read" }];
    await openFiles(state);
    expect(screen.getByRole("treeitem", { name: /README.md/ }).querySelector(".incontext")).toBeTruthy();
    expect(screen.getByRole("treeitem", { name: /src/ }).querySelector(".incontext")).toBeNull();
  });

  it("shows the cache toggle as an icon button that keeps its label", async () => {
    await openFiles();
    const toggle = screen.getByRole("button", { name: "Show cache folders" });
    expect(toggle.textContent).toBe("");
    expect(toggle.querySelector("svg")).toBeTruthy();
    expect(toggle.getAttribute("aria-pressed")).toBe("false");
  });

  it("puts the used mark after the file name", async () => {
    const state = view(); state.accessed_files = [{ path: "README.md", access: "read" }];
    await openFiles(state);
    const row = screen.getByRole("treeitem", { name: /README.md/ });
    const dot = row.querySelector(".incontext");
    expect(dot?.previousElementSibling?.classList.contains("name")).toBe(true);
  });

  it("tints config dotfiles like other config files", async () => {
    await openFiles();
    expect(screen.getByRole("treeitem", { name: /^\.env/ }).querySelector(".ext-config")).toBeTruthy();
    expect(screen.getByRole("treeitem", { name: /\.gitignore/ }).querySelector(".ext-config")).toBeTruthy();
    expect(screen.getByRole("treeitem", { name: /README.md/ }).querySelector(".ext-doc")).toBeTruthy();
  });

  it("does not show a history disclaimer when the workspace is still readable", async () => {
    vi.spyOn(api, "workspaces").mockResolvedValue({
      selected_project_id: "project",
      projects: [{ project_id: "project", name: "project", root: "/project", exists: true }],
    });
    vi.spyOn(api, "workspaceTree").mockImplementation(async (_id, path = "") => {
      if (path === "") return { path: "", entries: [entry("README.md")] };
      return { path, entries: [] };
    });
    const state = view();
    state.session.active = false;
    await openFiles(state);
    expect(screen.queryByText(/may have changed/i)).toBeNull();
    expect(screen.queryByText(/Resume this session to browse/)).toBeNull();
  });

  it("keeps the tree on screen and spins the refresh icon while it reloads", async () => {
    await openFiles();
    let release: () => void = () => undefined;
    vi.mocked(api.tree).mockImplementationOnce(() => new Promise((resolve) => { release = () => resolve({ path: "", entries: [entry("README.md")] }); }));
    const button = screen.getByRole("button", { name: "Refresh file tree" });
    fireEvent.click(button);
    expect(screen.getByRole("treeitem", { name: /README.md/ })).toBeTruthy();
    expect(screen.queryByRole("status")).toBeNull();
    expect(button.getAttribute("aria-busy")).toBe("true");
    release();
    await waitFor(() => expect(button.getAttribute("aria-busy")).toBe("false"));
  });

  it("keeps the filter behind a button until asked, and Escape puts it away", async () => {
    await openFiles();
    expect(screen.queryByRole("searchbox")).toBeNull();
    fireEvent.keyDown(screen.getByRole("treeitem", { name: /README.md/ }), { key: "/" });
    const box = screen.getByRole("searchbox", { name: "Filter files in this project" });
    expect(document.activeElement).toBe(box);
    fireEvent.keyDown(box, { key: "Escape" });
    expect(screen.queryByRole("searchbox")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Filter files in this project" }));
    fireEvent.keyDown(screen.getByRole("searchbox"), { key: "f", metaKey: true });
    expect(screen.getByRole("searchbox")).toBeTruthy();
  });

  it("shows matches under the project header and clears back to the tree", async () => {
    vi.spyOn(api, "search").mockResolvedValue({ kind: "file", results: [{ path: "src/a.ts", name: "a.ts", kind: "file" }] });
    const state = view(); state.accessed_files = [{ path: "README.md", access: "read" }];
    await openFiles(state);
    fireEvent.click(screen.getByRole("button", { name: "Filter files in this project" }));
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "a.ts" } });
    expect(await screen.findByRole("region", { name: "Matching files" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Refresh file tree" })).toBeTruthy();
    fireEvent.blur(screen.getByRole("searchbox"));
    expect(screen.getByRole("searchbox")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Clear filter" }));
    expect(screen.queryByRole("searchbox")).toBeNull();
    expect(await screen.findByRole("treeitem", { name: /README.md/ })).toBeTruthy();
  });

  it("offers a one-click return to search results after revealing a match in the tree", async () => {
    vi.spyOn(api, "search").mockResolvedValue({ kind: "files", results: [{ path: "src/a.ts" }] } as never);
    await openFiles();
    fireEvent.click(screen.getByRole("button", { name: "Filter files in this project" }));
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "a.ts" } });
    fireEvent.click(await screen.findByRole("button", { name: "Reveal in tree" }));
    const back = await screen.findByRole("button", { name: "Back to search" });
    fireEvent.click(back);
    expect((screen.getByRole("searchbox") as HTMLInputElement).value).toBe("a.ts");
  });

  it("shows the full path on hover instead of repeating a root file's name", async () => {
    await openFiles();
    expect(screen.getByRole("treeitem", { name: /README.md/ }).getAttribute("title")).toBe("/project/README.md");
    fireEvent.click(screen.getByRole("treeitem", { name: /src/ }));
    expect(screen.getByRole("treeitem", { name: /src/ }).getAttribute("title")).toBe("/project/src");
    expect((await screen.findByRole("treeitem", { name: /a.ts/ })).getAttribute("title")).toBe("/project/src/a.ts");
  });

  it("names the project and shows the change count without a status legend in the pane head", async () => {
    await openFiles();
    const head = document.querySelector(".files-project-head")!;
    expect(head.querySelector("b")?.textContent).toBe("project");
    await waitFor(() => expect(head.textContent).toMatch(/1 changed/));
    // Tree rows already color M and A; the legend only took header room.
    expect(head.querySelector(".c-amber, .c-green")).toBeNull();
  });
});

describe("Markdown files", () => {
  const openReadme = async () => {
    vi.spyOn(api, "file").mockResolvedValue({ content: "# Shop\n\nOne line\nand the next." } as never);
    await openFiles();
    fireEvent.click(screen.getByRole("treeitem", { name: /README.md/ }));
  };

  it("read as documents, with the source one click away and remembered", async () => {
    await openReadme();
    expect(await screen.findByRole("heading", { name: "Shop" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Show source" }));
    expect(screen.queryByRole("heading", { name: "Shop" })).toBeNull();
    expect(document.querySelector(".file-view-code")?.textContent).toContain("# Shop");
    cleanup();
    await openReadme();
    expect((await screen.findByRole("button", { name: "Show source" })).getAttribute("aria-pressed")).toBe("true");
  });

  it("keep their front matter apart", () => {
    expect(documentText("---\nname: pr\n---\nBody")).toBe("```yaml\nname: pr\n```\n\nBody");
    expect(documentText("Body\n\n---\n\nMore")).toBe("Body\n\n---\n\nMore");
  });
});

describe("An open file", () => {
  const openA = async (content: string, onReference?: (path: string, lines?: string) => void) => {
    const read = vi.spyOn(api, "file")
      .mockResolvedValue({ path: "src/a.ts", content, binary: false, version: "1" });
    render(<Inspector state={view()} sessionId={sid} open close={() => undefined} onReference={onReference} />);
    openPanel("files");
    fireEvent.click(await screen.findByRole("treeitem", { name: /src/ }));
    fireEvent.click(await screen.findByRole("treeitem", { name: /a.ts/ }));
    await waitFor(() => expect(document.querySelector(".files-preview .cv-row")).toBeTruthy());
    return read;
  };

  it("follows changes on disk and asks only for a newer version", async () => {
    const read = await openA("one");
    read.mockResolvedValue({ path: "src/a.ts", content: "", binary: false, version: "1", unchanged: true });
    fireEvent(document, new Event("visibilitychange"));
    await waitFor(() => expect(read).toHaveBeenLastCalledWith(sid, "src/a.ts", undefined, "1"));
    expect(screen.getByText("one")).toBeTruthy();
    read.mockResolvedValue({ path: "src/a.ts", content: "two", binary: false, version: "2" });
    await waitFor(() => {
      fireEvent(document, new Event("visibilitychange"));
      expect(screen.getByText("two")).toBeTruthy();
    });
  });

  it("names the lines picked by their numbers in the message", async () => {
    const onReference = vi.fn();
    await openA("one\ntwo\nthree\nfour", onReference);
    const numbers = document.querySelectorAll(".files-preview .cv-num");
    fireEvent.mouseDown(numbers[1]);
    fireEvent.mouseDown(numbers[2], { shiftKey: true });
    expect([...document.querySelectorAll(".cv-marked .cv-num")].map((node) => node.textContent)).toEqual(["2", "3"]);
    fireEvent.click(screen.getByRole("button", { name: "Add to message" }));
    expect(onReference).toHaveBeenCalledWith("src/a.ts", "2-3");
    expect(document.querySelector(".cv-marked")).toBeNull();
  });

  it("shows a long file a page at a time and says when only its beginning was sent", async () => {
    vi.spyOn(api, "file").mockResolvedValue({ path: "src/a.ts", binary: false, truncated: true, size: 5 * 1024 * 1024,
      content: Array.from({ length: 4002 }, (_, index) => `line ${index + 1}`).join("\n") });
    await openFiles();
    fireEvent.click(screen.getByRole("treeitem", { name: /src/ }));
    fireEvent.click(await screen.findByRole("treeitem", { name: /a.ts/ }));
    expect(await screen.findByText("Lines 1–4000 of 4002")).toBeTruthy();
    expect(screen.getByText(/only its beginning is shown/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Later lines" }));
    expect(screen.getByText("line 4002")).toBeTruthy();
    expect(screen.queryByText("line 4000")).toBeNull();
  });
});

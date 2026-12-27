import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setLocale } from "../../i18n";
import { ToolCard, toolCardFromState, toolCardFromTimeline } from "../cards/ToolCard";
import { CodeView } from "./CodeView";
import { CodeWrapContext } from "./codeWrap";
import { MarkdownContent } from "./Markdown";
import { parseFileLink, parseFileReference } from "./fileRef";
import { languageForPath } from "./highlight";
import { LatestPlanContext } from "../timeline/latestPlan";
import { FileContext, OpenFileContext } from "./openFile";

beforeEach(() => setLocale("en"));
afterEach(() => { cleanup(); setLocale("en"); });

it("picks a grammar from the file name", () => {
  expect(languageForPath("src/app/main.py")).toBe("python");
  expect(languageForPath("web/src/App.tsx")).toBe("tsx");
  expect(languageForPath("Dockerfile")).toBe("dockerfile");
  expect(languageForPath("notes.unknown")).toBeUndefined();
  expect(languageForPath(undefined)).toBeUndefined();
});

it("shows each line number once and marks the focused line", () => {
  render(<CodeView lines={[{ num: 283, text: "a = 1" }, { num: 284, text: "b = 2" }]} focusLine={284} />);
  expect([...document.querySelectorAll(".cv-num")].map((node) => node.textContent)).toEqual(["283", "284"]);
  expect(document.querySelector(".cv-focus")?.textContent).toBe("284b = 2");
});

it("counts the lines a read returned and opens the file at its first line", () => {
  const openFile = vi.fn();
  render(<OpenFileContext.Provider value={openFile}>
    <ToolCard name="read" phase="succeeded" args={{ file: "src/a.py" }} data={{ content: "283|x = 1\n284|y = 2\n", start_line: 283, end_line: 284 }} />
  </OpenFileContext.Provider>);
  expect(screen.getByText("2 lines")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { expanded: false }));
  fireEvent.click(screen.getByRole("button", { name: /Open in Files/ }));
  expect(openFile).toHaveBeenCalledWith("src/a.py", 283);
  fireEvent.click(screen.getByText("y = 2"));
  expect(openFile).toHaveBeenLastCalledWith("src/a.py", 284);
});

it("opens a search hit's file at its line", () => {
  const openFile = vi.fn();
  render(<OpenFileContext.Provider value={openFile}>
    <ToolCard name="grep" phase="succeeded" args={{ pattern: "Busy" }} data={{ matches: [{ path: "a.py", line: 9, text: "raise Busy()" }] }} />
  </OpenFileContext.Provider>);
  fireEvent.click(screen.getByRole("button", { expanded: false }));
  const hit = screen.getByRole("button", { name: /a\.py9raise Busy/ });
  fireEvent.click(hit);
  expect(openFile).toHaveBeenCalledWith("a.py", 9);
  fireEvent.keyDown(hit, { key: "Enter" });
  expect(openFile).toHaveBeenCalledTimes(2);
});

/** Plan cards other than the latest start folded; open one the way a person would. */
function openPlan() {
  if (!document.querySelector(".plan-tool.open")) fireEvent.click(screen.getByRole("button", { name: /UpdatePlan/ }));
}

it("shows a plan as a checklist and singles out the step an update changed", () => {
  const plan = { objective: "Ship the fix", steps: [
    { id: "step_1", title: "Check the rollback", status: "completed", note: "Rollback is right" },
    { id: "step_2", title: "Add a test", status: "in_progress", note: "" },
    { id: "step_3", title: "Run the suite", status: "pending", note: "" },
  ] };
  render(<ToolCard name="update_plan" phase="succeeded" args={{ step_id: "step_1", status: "completed" }} data={plan} />);
  openPlan();
  expect(screen.getByText("1 / 3")).toBeTruthy();
  expect(screen.getAllByText("Check the rollback")).toHaveLength(1);
  const items = [...document.querySelectorAll(".plan-checklist li")];
  expect(items.map((item) => ["completed", "in_progress", "pending", "focus", "dim"].filter((name) => item.classList.contains(name)).join(" ")))
    .toEqual(["completed focus", "in_progress dim", "pending dim"]);
  expect(screen.getByText("Rollback is right")).toBeTruthy();
  expect(screen.getByText("Ship the fix")).toBeTruthy();
});

const planDisplay = { objective: "Ship the fix", steps: [
  { id: "step_1", title: "Check the rollback", status: "completed", note: "" },
  { id: "step_2", title: "Add a test", status: "in_progress", note: "" },
] };
const planAck = "Plan updated: 1/2 steps done, step_2 in progress.";

function expectPlanChecklist() {
  expect(screen.getByText("1 / 2")).toBeTruthy();
  expect(screen.queryByText(planAck)).toBeNull();
  const items = [...document.querySelectorAll(".plan-checklist li")];
  expect(items.map((item) => ["completed", "in_progress"].find((name) => item.classList.contains(name)))).toEqual(["completed", "in_progress"]);
  expect(items.some((item) => item.classList.contains("focus") || item.classList.contains("dim"))).toBe(false);
}

it("renders a timeline plan card from the result's display field, not the short model-facing data", () => {
  render(toolCardFromTimeline({ id: "p", kind: "tool", name: "update_plan", phase: "succeeded", arguments: {}, result: { ok: true, data: planAck, display: planDisplay } }));
  openPlan();
  expectPlanChecklist();
});

it("renders a live plan card from the finished event's display field", () => {
  render(toolCardFromState({ call_id: "p", name: "update_plan", phase: "succeeded", ok: true, data: planAck, display: planDisplay }));
  openPlan();
  expectPlanChecklist();
});

it("shows a rejected plan update as the unchanged plan, not a red failure", () => {
  const err = "step_2 is in progress. Finish, block, or skip it before starting step_3.";
  const display = { objective: "Ship the fix", steps: [
    { id: "step_1", title: "Check the rollback", status: "completed", note: "" },
    { id: "step_2", title: "Add a test", status: "in_progress", note: "" },
    { id: "step_3", title: "Run the suite", status: "pending", note: "" },
  ], rejected: { code: "plan.step_busy", params: { active_id: "step_2", step_id: "step_3" } } };
  const { container } = render(toolCardFromTimeline({ id: "p", kind: "tool", name: "update_plan", phase: "failed",
    arguments: { steps: [{ id: "step_3", title: "Run the suite", status: "in_progress" }] }, result: { ok: false, err, data: {}, display } }));
  openPlan();
  expect(screen.getByText("Not applied")).toBeTruthy();
  expect(screen.queryByText("failed")).toBeNull();
  expect(container.querySelector(".step-icon.failed")).toBeNull();
  expect(container.querySelector(".tool-card-body.failed")).toBeNull();
  expect(screen.getByText(err)).toBeTruthy();
  const items = [...document.querySelectorAll(".plan-checklist li")];
  expect(items.map((item) => ["completed", "in_progress", "pending", "dim", "blocker", "focus"].filter((name) => item.classList.contains(name)).join(" ")))
    .toEqual(["completed dim", "in_progress blocker", "pending focus"]);
  expect(items[2].textContent).toContain("Tried: In progress");
});

it("folds a plan update into a tool row that says what it did and how far the plan is", () => {
  const item = { id: "p", call_id: "p", kind: "tool" as const, name: "update_plan", phase: "succeeded",
    arguments: { steps: [{ id: "step_1", status: "completed" }, { id: "step_2", status: "in_progress" }] },
    result: { ok: true, data: planAck, display: planDisplay } };
  const { container } = render(toolCardFromTimeline(item));
  const head = screen.getByRole("button", { name: /UpdatePlan/ });
  expect(head.getAttribute("aria-expanded")).toBe("false");
  expect(head.querySelector(".tool-arg")?.textContent).toBe("In progress · Add a test");
  expect(head.querySelector(".tool-meta")?.textContent).toContain("1 / 2");
  expect(container.querySelector(".plan-checklist")).toBeNull();
  fireEvent.click(head);
  expect(container.querySelector(".plan-checklist")).toBeTruthy();
  fireEvent.click(head);
  expect(container.querySelector(".plan-checklist")).toBeNull();
});

it("opens only the latest applied plan update", () => {
  const item = (id: string) => ({ id, call_id: id, kind: "tool" as const, name: "update_plan", phase: "succeeded",
    arguments: {}, result: { ok: true, data: planAck, display: planDisplay } });
  const { container } = render(<LatestPlanContext.Provider value="new">
    {toolCardFromTimeline(item("old"))}{toolCardFromTimeline(item("new"))}
  </LatestPlanContext.Provider>);
  const cards = [...container.querySelectorAll(".plan-tool")];
  expect(cards.map((card) => card.classList.contains("open"))).toEqual([false, true]);
});

it("folds the latest plan once every step is done", () => {
  const steps = [{ id: "1", title: "One", status: "completed" }, { id: "2", title: "Two", status: "skipped" }];
  const { container } = render(<LatestPlanContext.Provider value="p">
    {toolCardFromTimeline({ id: "p", call_id: "p", kind: "tool", name: "update_plan", phase: "succeeded",
      arguments: {}, result: { ok: true, data: planAck, display: { objective: "Both", steps } } })}
  </LatestPlanContext.Provider>);
  expect(container.querySelector(".plan-tool")?.classList.contains("open")).toBe(false);
});

it("ends bold text at Chinese punctuation, and leaves other asterisks", () => {
  const html = (content: string) => render(<MarkdownContent content={content} />).container.querySelector("p")?.innerHTML;
  expect(html("**例外：**如果没有")).toBe("<strong>例外：</strong>如果没有");
  expect(html("改用**“新名字”**后重试")).toBe("改用<strong>“新名字”</strong>后重试");
  expect(html("**结果（*快*）**已保存，**另外**也好"))
    .toBe("<strong>结果（<em>快</em>）</strong>已保存，<strong>另外</strong>也好");
  expect(html("甲 ** 乙，** 丙")).toBe("甲 ** 乙，** 丙");
  expect(html("`**例外：**如果`")).toContain("**例外：**如果</code>");
});

it("links an address written as code", () => {
  const { container } = render(<MarkdownContent
    content={"Open `http://localhost:4173`, or [`https://a.example`](https://b.example) and `http://`."} />);
  expect([...container.querySelectorAll("a")].map((link) => [link.getAttribute("href"), link.textContent])).toEqual([
    ["http://localhost:4173", "http://localhost:4173"], ["https://b.example", "https://a.example"],
  ]);
  expect(container.querySelector("a")?.getAttribute("target")).toBe("_blank");
});

it("shows a turned-down plan update with no plan yet as one warning, not the error twice", () => {
  const err = "Unknown step id: step_1";
  const { container } = render(toolCardFromTimeline({ id: "p", kind: "tool", name: "update_plan", phase: "failed",
    arguments: {}, result: { ok: false, err, data: {}, display: { rejected: { code: "plan.step_busy", params: { step_id: "step_1" } } } } }));
  expect(screen.getByText("UpdatePlan")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /UpdatePlan/ }));
  expect(screen.getAllByText(err)).toHaveLength(1);
  expect(container.querySelector(".tool-error.warning")?.textContent).toContain(err);
});

it("shows a call that failed before running as its error type and message", () => {
  const err = "InputValidationError: update_plan argument $/steps[0] 'title' is a required property";
  const { container } = render(toolCardFromTimeline({ id: "p", kind: "tool", name: "update_plan", phase: "failed",
    arguments: {}, result: { ok: false, err, data: {} } }));
  if (!container.querySelector(".tool-card.open")) fireEvent.click(screen.getByRole("button", { name: /UpdatePlan/ }));
  const block = container.querySelector(".tool-error.danger");
  expect(block?.querySelector(".tool-error-type")?.textContent).toBe("InputValidationError");
  expect(block?.querySelector("p")?.textContent).toBe("update_plan argument $/steps[0] 'title' is a required property");
  expect(container.querySelector(".term-body")).toBeNull();
});

it("wraps code views by the setting unless a view says otherwise", () => {
  const lines = [{ num: 1, text: "x".repeat(300) }];
  const { container, rerender } = render(<CodeView lines={lines} />);
  expect(container.querySelector(".cv")?.classList.contains("cv-wrap")).toBe(false);
  rerender(<CodeWrapContext value><CodeView lines={lines} /></CodeWrapContext>);
  expect(container.querySelector(".cv")?.classList.contains("cv-wrap")).toBe(true);
  rerender(<CodeWrapContext value><CodeView lines={lines} wrap={false} /></CodeWrapContext>);
  expect(container.querySelector(".cv")?.classList.contains("cv-wrap")).toBe(false);
});

it("lets one reply code block switch wrapping without touching the others", () => {
  const { container } = render(<CodeWrapContext value>
    <MarkdownContent content={"```js\nconst a = 1;\n```\n\ntext\n\n```js\nconst b = 2;\n```"} />
  </CodeWrapContext>);
  const pres = () => [...container.querySelectorAll(".code-block pre")].map((pre) => pre.classList.contains("wrap"));
  expect(pres()).toEqual([true, true]);
  const [first] = screen.getAllByRole("button", { name: "Wrap long lines" });
  expect(first.getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(first);
  expect(pres()).toEqual([false, true]);
  expect(first.getAttribute("aria-pressed")).toBe("false");
});

it("parses workspace file references and ignores urls or version numbers", () => {
  expect(parseFileReference("src/app.ts:42")).toEqual({ path: "src/app.ts", line: 42 });
  expect(parseFileReference("./web/src/App.tsx#L10-L20")).toEqual({ path: "web/src/App.tsx", line: 10 });
  expect(parseFileReference("file:///repo/src/main.py#L7")).toEqual({ path: "/repo/src/main.py", line: 7 });
  expect(parseFileReference("Markdown.tsx")).toEqual({ path: "Markdown.tsx" });
  expect(parseFileReference("App.tsx:116")).toEqual({ path: "App.tsx", line: 116 });
  expect(parseFileReference("src/host.py:300-364")).toEqual({ path: "src/host.py", line: 300 });
  expect(parseFileReference("https://example.com/a.ts:116")).toBeNull();
  expect(parseFileReference("https://example.com/a.ts")).toBeNull();
  expect(parseFileReference("v1.2.3")).toBeNull();
  expect(parseFileReference("npm run test")).toBeNull();
});

it("highlights and opens only server-verified files and requests resolution for unknown candidates", () => {
  const openFile = vi.fn();
  const requestResolve = vi.fn();
  const table: Record<string, string | null> = {
    "src/main.py": "src/main.py",
    "App.tsx": "web/src/App.tsx",
    "/repo/README.md": "README.md",
    "src/fake.ts": null,
  };
  const resolve = (rawPath: string) => (rawPath in table ? table[rawPath] : undefined);
  const { container } = render(
    <FileContext.Provider value={{ resolve, requestResolve }}>
      <OpenFileContext.Provider value={openFile}>
        <MarkdownContent
          content={
            "Check `src/main.py:12`, `App.tsx`, `src/fake.ts`, `pending.ts`, "
            + "[link](file:///repo/README.md#L5), `v1.2.3`, and [web](https://example.com)."
          }
        />
      </OpenFileContext.Provider>
    </FileContext.Provider>,
  );

  expect(screen.getByText("src/main.py:12").getAttribute("data-file-resolvable")).toBe("true");
  expect(screen.getByText("App.tsx").getAttribute("data-file-resolvable")).toBe("true");
  expect(screen.getByText("src/fake.ts").getAttribute("data-file-resolvable")).toBeNull();
  expect(screen.getByText("pending.ts").getAttribute("data-file-resolvable")).toBeNull();
  expect(requestResolve).toHaveBeenCalledTimes(1);
  expect(requestResolve).toHaveBeenCalledWith("pending.ts");

  fireEvent.click(screen.getByText("src/main.py:12"));
  expect(openFile).toHaveBeenLastCalledWith("src/main.py", 12);

  fireEvent.click(screen.getByText("App.tsx"));
  expect(openFile).toHaveBeenLastCalledWith("web/src/App.tsx", undefined);

  fireEvent.click(screen.getByText("link"));
  expect(openFile).toHaveBeenLastCalledWith("README.md", 5);

  const countBefore = openFile.mock.calls.length;
  fireEvent.click(screen.getByText("src/fake.ts"));
  fireEvent.click(screen.getByText("v1.2.3"));
  fireEvent.click(screen.getByText("web"));
  expect(openFile).toHaveBeenCalledTimes(countBefore);
  expect(container.querySelector('[data-file-path="v1.2.3"]')).toBeNull();
});

it("reads any name in a link, with the addresses models write", () => {
  expect(parseFileLink("sandbox:/repo/clean.csv")).toEqual({ path: "/repo/clean.csv" });
  expect(parseFileLink("sandbox:///repo/clean.csv")).toEqual({ path: "/repo/clean.csv" });
  expect(parseFileLink("file:///repo/a%20b.md#L5")).toEqual({ path: "/repo/a b.md", line: 5 });
  expect(parseFileLink("%E6%8A%A5%E5%91%8A.md")).toEqual({ path: "./报告.md" });
  expect(parseFileLink("docs/start.md#update-it")).toEqual({ path: "docs/start.md" });
  expect(parseFileLink("./out/")).toEqual({ path: "./out" });
  for (const other of ["https://example.com", "mailto:a@example.com", "#part", "//example.com/a", "javascript:alert(1)"]) {
    expect(parseFileLink(other)).toBeNull();
  }
});

it("opens a linked file in the panel and never leaves the page for one", () => {
  const openFile = vi.fn();
  const resolve = (path: string) => (path === "/repo/clean.csv" ? "clean.csv" : null);
  render(<FileContext.Provider value={{ resolve }}><OpenFileContext.Provider value={openFile}>
    <MarkdownContent content={"[data](sandbox:/repo/clean.csv) and [gone](gone.csv)"} />
  </OpenFileContext.Provider></FileContext.Provider>);
  expect(fireEvent.click(screen.getByText("data"))).toBe(false);
  expect(openFile).toHaveBeenCalledWith("clean.csv", undefined);
  expect(fireEvent.click(screen.getByText("gone"))).toBe(false);
  expect(openFile).toHaveBeenCalledTimes(1);
  expect(screen.getByText("gone").hasAttribute("data-file-resolvable")).toBe(false);
});

it("draws a picture of the project in the answer, and names one that is not there", () => {
  const openFile = vi.fn();
  const resolve = (path: string) => (path === "out/sales.png" ? path : null);
  render(<FileContext.Provider value={{ resolve, pictureUrl: (path) => `/picture?path=${path}` }}>
    <OpenFileContext.Provider value={openFile}>
      <MarkdownContent content={"![Sales](out/sales.png)\n\n![Lost](lost.png)"} />
    </OpenFileContext.Provider></FileContext.Provider>);
  const picture = screen.getByRole("img", { name: "Sales" });
  expect(picture.getAttribute("src")).toBe("/picture?path=out/sales.png");
  fireEvent.click(picture);
  expect(openFile).toHaveBeenCalledWith("out/sales.png", undefined);
  expect(screen.getByText("Lost")).toBeTruthy();
  fireEvent.error(picture);
  expect(screen.queryByRole("img")).toBeNull();
  expect(screen.getByText("Sales")).toBeTruthy();
});

it("follows a table of contents, and names pictures on the web instead of loading them", () => {
  const scrolled = vi.fn();
  Element.prototype.scrollIntoView = function () { scrolled(this.textContent); };
  const badge = "[![CI](https://example.com/badge.svg)](https://example.com/ci) ![Photo](https://example.com/p.png)";
  render(<MarkdownContent content={`[Go](#快速-start--go)\n\n${badge}\n\n## 快速 Start / Go!`} />);
  expect(fireEvent.click(screen.getByText("Go"))).toBe(false);
  expect(scrolled).toHaveBeenCalledWith("快速 Start / Go!");
  expect(screen.queryByRole("img")).toBeNull();
  expect(screen.getByRole("link", { name: "CI" }).getAttribute("href")).toBe("https://example.com/ci");
  expect(screen.getByRole("link", { name: "Photo" }).getAttribute("href")).toBe("https://example.com/p.png");
});

it("opens web links beside the console, while other links stay in it", () => {
  render(<MarkdownContent content={"[docs](https://example.com/a) and [part](#part)"} />);
  const link = screen.getByRole("link", { name: "docs" });
  expect(link.getAttribute("target")).toBe("_blank");
  expect(link.getAttribute("rel")).toBe("noopener noreferrer");
  expect(screen.getByRole("link", { name: "part" }).getAttribute("target")).toBeNull();
});

it("names a picture it has no address for", () => {
  const { container } = render(<MarkdownContent content={"![Logo](img/a.png) ![](b.png) ![Web](data:image/png;base64,AA==)"} />);
  expect(screen.getByText("Logo").tagName).toBe("EM");
  expect([...container.querySelectorAll("img")].map((image) => image.alt)).toEqual(["Web"]);
});

it("keeps the marks of a task list", () => {
  render(<MarkdownContent content={"- [x] Read the folders\n- [ ] Add tests\n- plain"} />);
  expect(screen.getAllByRole("listitem").map((item) => item.textContent?.replace(/\s+/g, " ").trim()))
    .toEqual(["☑ Read the folders", "☐ Add tests", "plain"]);
});

it("shows line count and collapse toggle only on long code blocks, and stays expanded by default", () => {
  const shortCode = "```python\nx = 1\ny = 2\n```";
  const longLines = Array.from({ length: 30 }, (_, index) => `line_${index + 1} = ${index}`).join("\n");
  const longCode = `\`\`\`python\n${longLines}\n\`\`\``;
  const { container, rerender } = render(<MarkdownContent content={shortCode} />);
  expect(container.querySelector(".code-lines")).toBeNull();
  expect(screen.queryByRole("button", { name: "Collapse code" })).toBeNull();

  rerender(<MarkdownContent content={longCode} />);
  expect(container.querySelector(".code-lines")?.textContent).toBe("30 lines");
  expect(container.querySelector("pre")?.textContent).toContain("line_30 = 29");
  const toggle = screen.getByRole("button", { name: "Collapse code" });
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
  fireEvent.click(toggle);
  // Collapsing keeps a 6-line faded preview and offers a bottom expand bar.
  expect(container.querySelector("pre")?.textContent).toContain("line_6 = 5");
  expect(container.querySelector("pre")?.textContent).not.toContain("line_7 = 6");
  expect(screen.getByRole("button", { name: "Expand code" }).getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(screen.getByRole("button", { name: "Show 24 more lines" }));
  expect(container.querySelector("pre")?.textContent).toContain("line_30 = 29");
});

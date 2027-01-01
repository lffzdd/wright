import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { SectionContext } from "../panels/settings/entries";
import type { DraftPolicy } from "../../app/useDrafts";
import { useWorks } from "../../app/useWorks";
import type { BlocksView, KnowledgeStatusView, McpConfigView, PluginRow, SkillSwitchesView, Work } from "../../types";
import { DialogHost } from "../ui/dialogs";
import { SharedWorkView } from "./SharedWorkView";
import { StartersEditor } from "./StartersEditor";
import { WorkCard } from "./WorkCard";
import { boardOf, fromBoard, WorkBricksContext, type Pick } from "./workBricks";
import { WorkPicks } from "./WorkPicks";
import { WorkSchedules } from "./WorkSchedules";
import { WorkSources } from "./WorkSources";
import { worksEntries, type WorksHost } from "./worksEntries";
import { WorksPage } from "./WorksPage";

const review: Work = {
  id: "review", name: "Review", description: "Reads changes", icon: "review", color: "orange", instructions: "Be strict.",
  instruction_tokens: 3, model: "", effort: "", blocks: ["plan"], works: [], knowledge: [], servers: [], skills: [], mention_tokens: 5, starters: [{ title: "Diff", prompt: "Read the diff" }],
  builtin: true, changed: false,
};

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.useRealTimers(); localStorage.clear(); });

describe("works", () => {
  it("starts with Wright, with a work once it is picked, and with Wright again when that is gone", async () => {
    vi.spyOn(api, "works").mockResolvedValue({ works: [review] });
    vi.spyOn(api, "deleteWork").mockResolvedValue({ works: [] });
    const drafts: { draftPolicy: DraftPolicy } = { draftPolicy: { interaction_mode: "agent", permission_mode: "default" } };
    const { result } = renderHook(() => useWorks(true, vi.fn(), () => "p"));
    await waitFor(() => expect(result.current.works).toHaveLength(2));
    expect(result.current.current.id).toBe("wright");
    act(() => result.current.choose("review"));
    expect(result.current.asDraft(drafts).draftPolicy.work).toBe("review");
    await act(() => result.current.remove("review"));
    expect(result.current.current.id).toBe("wright");
    expect(result.current.asDraft(drafts).draftPolicy.work).toBeUndefined();
  });

  it("takes back a change that could not be saved", async () => {
    vi.spyOn(api, "works").mockResolvedValue({ works: [review] });
    vi.spyOn(api, "saveWork").mockRejectedValue(new Error("disk full"));
    const onError = vi.fn();
    const { result } = renderHook(() => useWorks(true, onError, () => "p"));
    await waitFor(() => expect(result.current.works).toHaveLength(2));
    await act(() => result.current.save("review", { blocks: [] }));
    expect(onError).toHaveBeenCalledOnce();
    expect(result.current.find("review")?.blocks).toEqual(["plan"]);
  });

  it("lists the default first, opens the editor with a click, and begins from the menu", async () => {
    vi.spyOn(api, "works").mockResolvedValue({ works: [review] });
    const { result } = renderHook(() => useWorks(true, vi.fn(), () => "p"));
    await waitFor(() => expect(result.current.works).toHaveLength(2));
    const onStart = vi.fn();
    const onEdit = vi.fn();
    render(<WorksPage works={result.current} onStart={onStart} onEdit={onEdit} onError={vi.fn()} />);
    expect(screen.getAllByRole("listitem").map((row) => row.querySelector("button")?.textContent)).toEqual(["Default", "Review"]);
    fireEvent.click(screen.getAllByRole("button", { name: /Review”?$/ }).at(-1) as HTMLElement);
    fireEvent.click(screen.getByRole("menuitem", { name: "Start using it" }));
    fireEvent.click(screen.getByRole("button", { name: "Edit “Default”" }));
    expect(onStart).toHaveBeenCalledWith("review");
    expect(onEdit).toHaveBeenCalledWith("wright");
  });

  it("leads from the search of the settings to the one place where it is changed", () => {
    const onEdit = vi.fn();
    const blocks = { view: { blocks: [{ id: "browser", group: "online" }] } };
    const works = { works: [review], onEdit } as unknown as WorksHost;
    const ctx = { tr: (key: string) => key, works, blocks, searching: true } as unknown as SectionContext;
    const entries = worksEntries(ctx);
    expect(entries.map(({ id }) => id)).toEqual(["work-review", "block-browser"]);
    render(<>{entries.map(({ id, node }) => <div key={id}>{node}</div>)}</>);
    screen.getAllByRole("button").forEach((button) => fireEvent.click(button));
    expect(onEdit.mock.calls).toEqual([["review"], ["wright"]]);
    expect(worksEntries({ ...ctx, searching: false })).toEqual([]);
  });

  it("keeps the name it had while the field is empty, and counts what is typed at once", () => {
    const save = vi.fn();
    render(<WorkCard work={review} save={save} />);
    const name = screen.getByRole("textbox", { name: "Name" }) as HTMLInputElement;
    fireEvent.change(name, { target: { value: "" } });
    expect(save).not.toHaveBeenCalled();
    fireEvent.blur(name);
    expect(name.value).toBe("Review");
    fireEvent.change(name, { target: { value: "Strict" } });
    expect(save).toHaveBeenCalledExactlyOnceWith({ name: "Strict" });
  });

  it("keeps a half-written way to begin out of the file until it is whole", () => {
    const save = vi.fn();
    render(<StartersEditor work={review} save={save} />);
    const type = (name: RegExp, value: string) => fireEvent.change(screen.getByRole("textbox", { name }), { target: { value } });
    fireEvent.click(screen.getByRole("button", { name: "Add one" }));
    type(/^Words on the button/, "Tests");
    expect(save).not.toHaveBeenCalled();
    type(/^What it says/, "Write tests");
    const diff = { title: "Diff", prompt: "Read the diff" };
    expect(save).toHaveBeenCalledExactlyOnceWith({ starters: [diff, { title: "Tests", prompt: "Write tests" }] });
    // Without words of its own the button shows how the sentence begins.
    type(/^Words on the button/, "");
    type(/^What it says/, "Write the tests. Then run them");
    expect(save).toHaveBeenLastCalledWith({
      starters: [diff, { title: "Write the tests", prompt: "Write the tests. Then run them" }] });
    fireEvent.click(screen.getByRole("button", { name: "Fold up" }));
    expect(screen.getByRole("button", { name: "Write the tests" })).toBeTruthy();
  });
});

it("puts works on and takes them off together with the block they need", () => {
  expect(fromBoard(["plan"], ["plan", "work:review"])).toEqual({ blocks: ["plan", "agents"], works: ["review"] });
  expect(fromBoard(["agents", "work:review"], ["work:review"])).toEqual({ blocks: [], works: [] });
  expect(fromBoard(["agents", "work:review"], ["agents"])).toEqual({ blocks: ["agents"], works: [] });
});

it("lists when a work starts by itself, and adds a time for it", async () => {
  const every = { type: "interval", every_seconds: 3600 };
  vi.spyOn(api, "projectSchedules").mockResolvedValue([
    { id: "a", name: "Friday", status: "active", trigger: every, run_config: { work: "review" } },
    { id: "b", name: "Other", status: "active", trigger: every, run_config: {} },
  ]);
  const create = vi.spyOn(api, "createSchedule").mockResolvedValue({});
  render(<WorkSchedules work={review} projectId="p" openSession={vi.fn()} onError={vi.fn()} />);
  expect(await screen.findByText("Friday")).toBeTruthy();
  expect(screen.queryByText("Other")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Add a time" }));
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Daily" } });
  fireEvent.change(screen.getByLabelText("Prompt"), { target: { value: "Review it" } });
  fireEvent.click(screen.getByRole("button", { name: "Create schedule" }));
  await waitFor(() => expect(create).toHaveBeenCalledWith("p", expect.objectContaining({ name: "Daily", work: "review" })));
});

it("shows what a file brings before the work is added", () => {
  const { container } = render(<SharedWorkView shared={{
    work: { ...review, name: "Lead", instructions: "Ask others." }, includes: [review], missing: ["nowhere"],
  }} />);
  expect([...container.querySelectorAll("pre")].map((item) => item.textContent)).toEqual(["Ask others.", "Be strict."]);
  expect(screen.getAllByText("Task plan").length + screen.getAllByText(/nowhere/).length).toBe(3);
});

const pick = (knowledge: Pick) => {
  const all = { chosen: [], choose: vi.fn() };
  return { projectId: "p", servers: all, skills: all, knowledge };
};

it("keeps a work to some servers and skills, and counts only what those cost", async () => {
  const skills = [{ id: "minutes", name: "Minutes", enabled: true }, { id: "old", name: "Old", enabled: false }];
  vi.spyOn(api, "skillSwitches").mockResolvedValue({ skills, errors: [], locked: false } as unknown as SkillSwitchesView);
  const servers = [{ name: "mail", enabled: true, url: "https://m.test" }];
  vi.spyOn(api, "mcpConfig").mockResolvedValue({ servers } as unknown as McpConfigView);
  const brought = [{ name: "suite", enabled: true, mcp_servers: ["docs"] }] as unknown as PluginRow[];
  vi.spyOn(api, "plugins").mockResolvedValue({ plugins: brought });
  const choose = vi.fn();
  const shown = (kind: "servers" | "skills", chosen: string[]) => <WorkBricksContext
    value={{ works: [], open: vi.fn(), choices: { ...pick({ chosen: [], choose }), [kind]: { chosen, choose } } }}>
    <WorkPicks kind={kind} /></WorkBricksContext>;
  const { rerender } = render(shown("servers", []));
  expect((await screen.findByRole<HTMLInputElement>("checkbox", { name: /^All that are on/ })).checked).toBe(true);
  fireEvent.click(screen.getByRole("checkbox", { name: "docs" }));
  expect(choose).toHaveBeenLastCalledWith(["docs"]);
  rerender(shown("skills", ["minutes", "gone"]));
  expect((await screen.findByRole<HTMLInputElement>("checkbox", { name: "Minutes" })).checked).toBe(true);
  // One that is off in the settings is nobody's; one that is no longer there can be taken out.
  expect(screen.queryByText("Old")).toBeNull();
  fireEvent.click(screen.getByRole("checkbox", { name: /^gone/ }));
  expect(choose).toHaveBeenLastCalledWith(["minutes"]);

  const block = { group: "online", switch: "", needs: "" } as const;
  const tools = ["mail", "docs"].map((name) => ({ name: `mcp__${name}__find`, tokens: 10 }));
  const view = { blocks: [
    { ...block, id: "mcp", tokens: 20, prompt_tokens: 0, tools, parts: { mail: 10, docs: 10 } },
    { ...block, id: "skills", tokens: 90, prompt_tokens: 60, tools: [], parts: { minutes: 20, old: 30 } },
  ], on: [] } as unknown as BlocksView;
  const [mcp, listed] = boardOf(view, { ...review, servers: ["mail"], skills: ["minutes"] }, []).blocks;
  expect([mcp.tokens, mcp.tools.map(({ name }) => name)]).toEqual([10, ["mcp__mail__find"]]);
  expect([listed.tokens, listed.prompt_tokens]).toEqual([60, 30]);
});

it("keeps a work to the documents picked for it", async () => {
  const source = { id: "setting:docs", name: "docs", path: "/p/docs" };
  const scope = { sources: [source], truncated: false, job: {} };
  vi.spyOn(api, "knowledgeIndex").mockResolvedValue(
    { project: scope, everywhere: { ...scope, sources: [] } } as unknown as KnowledgeStatusView);
  const choose = vi.fn();
  const shown = (chosen: string[]) => <WorkBricksContext
    value={{ works: [], open: vi.fn(), choices: pick({ chosen, choose }) }}>
    <WorkSources /></WorkBricksContext>;
  const { rerender } = render(shown([]));
  const all = await screen.findByRole<HTMLInputElement>("checkbox", { name: /^All of them/ });
  expect(all.checked).toBe(true);
  fireEvent.click(screen.getByRole("checkbox", { name: "docs" }));
  expect(choose).toHaveBeenLastCalledWith(["project:setting:docs"]);
  rerender(shown(["project:setting:docs", "project:path:/elsewhere"]));
  expect(screen.getByText("1 more from other projects")).toBeTruthy();
  fireEvent.click(all);
  expect(choose).toHaveBeenLastCalledWith([]);
});

it("takes up documents that are added where some are picked", async () => {
  const scope = (...ids: string[]) => ({
    sources: ids.map((id) => ({ id, name: id, path: id })), truncated: false, job: {},
  });
  const status = (...ids: string[]) => (
    { project: scope(...ids), everywhere: scope() }) as unknown as KnowledgeStatusView;
  vi.spyOn(api, "knowledgeIndex").mockResolvedValue(status("docs", "notes"));
  vi.spyOn(api, "addKnowledge").mockResolvedValue(status("docs", "notes", "prices"));
  const choose = vi.fn();
  render(<WorkBricksContext value={{ works: [], open: vi.fn(), choices: pick({ chosen: ["project:docs"], choose }) }}>
    <WorkSources /><DialogHost /></WorkBricksContext>);
  fireEvent.click(await screen.findByRole("button", { name: "Add" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Add a web page…" }));
  fireEvent.change(await screen.findByPlaceholderText("https://"), { target: { value: "https://example.com" } });
  fireEvent.submit(screen.getByPlaceholderText("https://"));
  await waitFor(() => expect(choose).toHaveBeenCalledWith(["project:docs", "project:prices"]));
});

it("runs a schedule of the work at once and shows how it went", async () => {
  const trigger = { type: "interval", every_seconds: 3600 };
  vi.spyOn(api, "projectSchedules").mockResolvedValue([
    { id: "a", name: "Friday", status: "active", trigger, run_config: { work: "review" } },
  ]);
  const act = vi.spyOn(api, "scheduleAction").mockResolvedValue({});
  vi.spyOn(api, "scheduleRuns").mockResolvedValue([{ id: "r", status: "completed", result: "**All** good", openable: true }]);
  const open = vi.fn(async () => undefined);
  render(<WorkSchedules work={review} projectId="p" openSession={open} onError={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "More for Friday" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Run now" }));
  expect((await screen.findByText("All")).tagName).toBe("STRONG");
  expect(act).toHaveBeenCalledWith("p", "a", "run", undefined);
  fireEvent.click(screen.getByRole("button", { name: "Open conversation" }));
  await waitFor(() => expect(open).toHaveBeenCalledWith("r"));
});

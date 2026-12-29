import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { DraftPolicy } from "../../app/useDrafts";
import { useWorks } from "../../app/useWorks";
import type { KnowledgeStatusView, Work } from "../../types";
import { DialogHost } from "../ui/dialogs";
import { SharedWorkView } from "./SharedWorkView";
import { InstructionsBrick, StartersEditor } from "./WorkCard";
import { fromBoard, WorkBricksContext } from "./workBricks";
import { noRuns } from "./testRuns";
import { WorkPicker } from "./WorkPicker";
import { WorkSchedules } from "./WorkSchedules";
import { WorkSources } from "./WorkSources";
import { shortList, WorksNav } from "./WorksNav";

const review: Work = {
  id: "review", name: "Review", description: "Reads changes", icon: "review", color: "orange", instructions: "Be strict.",
  instruction_tokens: 3, model: "", effort: "", blocks: ["plan"], works: [], knowledge: [], mention_tokens: 5, starters: [{ title: "Diff", prompt: "Read the diff" }],
  builtin: true, changed: false,
};

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.useRealTimers(); localStorage.clear(); });

describe("works", () => {
  it("starts with the work used last, and with Wright once that is gone", async () => {
    localStorage.setItem("wright.work", "review");
    vi.spyOn(api, "works").mockResolvedValue({ works: [review] });
    vi.spyOn(api, "deleteWork").mockResolvedValue({ works: [] });
    const drafts: { draftPolicy: DraftPolicy } = { draftPolicy: { interaction_mode: "agent", permission_mode: "default" } };
    const { result } = renderHook(() => useWorks(true, vi.fn()));
    await waitFor(() => expect(result.current.current.id).toBe("review"));
    expect(result.current.asDraft(drafts).draftPolicy.work).toBe("review");
    await act(() => result.current.remove("review"));
    expect(result.current.current.id).toBe("wright");
    expect(result.current.asDraft(drafts).draftPolicy.work).toBeUndefined();
  });

  it("takes back a change that could not be saved", async () => {
    vi.spyOn(api, "works").mockResolvedValue({ works: [review] });
    vi.spyOn(api, "saveWork").mockRejectedValue(new Error("disk full"));
    const onError = vi.fn();
    const { result } = renderHook(() => useWorks(true, onError));
    await waitFor(() => expect(result.current.works).toHaveLength(2));
    await act(() => result.current.save("review", { blocks: [] }));
    expect(onError).toHaveBeenCalledOnce();
    expect(result.current.find("review")?.blocks).toEqual(["plan"]);
    expect(result.current.saving).toBe(false);
  });

  it("begins a conversation with one click and opens the workbench with another", () => {
    const onStart = vi.fn();
    const onEdit = vi.fn();
    render(<WorksNav runs={noRuns()} works={[review]} current="review" onStart={onStart} onEdit={onEdit} />);
    fireEvent.click(screen.getByRole("button", { name: "Review" }));
    fireEvent.click(screen.getByRole("button", { name: "Open Review on the workbench" }));
    expect(onStart).toHaveBeenCalledWith("review");
    expect(onEdit).toHaveBeenCalledWith("review");
  });

  it("saves the instructions after a pause, and what is still waiting when the page goes away", () => {
    vi.useFakeTimers();
    const save = vi.fn();
    const { unmount } = render(<InstructionsBrick work={review} save={save} drafting={false} />);
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "Be kind." } });
    expect(save).not.toHaveBeenCalled();
    act(() => { vi.advanceTimersByTime(1_000); });
    expect(save).toHaveBeenCalledExactlyOnceWith({ instructions: "Be kind." });
    fireEvent.change(box, { target: { value: "Be brief." } });
    unmount();
    expect(save).toHaveBeenLastCalledWith({ instructions: "Be brief." });
  });

  it("keeps a half-written way to begin out of the file until it is whole", () => {
    const save = vi.fn();
    render(<StartersEditor work={review} save={save} />);
    fireEvent.click(screen.getByRole("button", { name: "Add one" }));
    const type = (index: number, value: string) => {
      const box = screen.getAllByRole("textbox")[index];
      fireEvent.change(box, { target: { value } });
      fireEvent.blur(box);
    };
    type(2, "Tests");
    expect(save).not.toHaveBeenCalled();
    type(3, "Write tests");
    expect(save).toHaveBeenCalledExactlyOnceWith({
      starters: [{ title: "Diff", prompt: "Read the diff" }, { title: "Tests", prompt: "Write tests" }],
    });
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

it("asks which work to begin with until one was chosen", async () => {
  vi.spyOn(api, "works").mockResolvedValue({ works: [review] });
  const { result } = renderHook(() => useWorks(true, vi.fn()));
  await waitFor(() => expect(result.current.works).toHaveLength(2));
  expect(result.current.first).toBe(true);
  render(<WorkPicker works={result.current.works} onStart={(id) => result.current.choose(id)} />);
  fireEvent.click(screen.getByRole("button", { name: /^Review/ }));
  await waitFor(() => expect(result.current.current.id).toBe("review"));
  expect(result.current.first).toBe(false);
});

it("lists the works used last when there are many, in their usual order", () => {
  const works = Array.from({ length: 9 }, (_, at) => ({ ...review, id: `w${at}`, name: `Work ${at}` }));
  const ids = (current: string, recent: string[]) => shortList(works, current, recent).map(({ id }) => id);
  expect(ids("w8", ["w7", "w2"])).toEqual(["w0", "w1", "w2", "w3", "w7", "w8"]);
  expect(shortList(works.slice(0, 6), "", [])).toHaveLength(6);
  render(<WorksNav runs={noRuns()} works={works} current="" onStart={vi.fn()} />);
  expect(screen.queryByText("Work 8")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "3 more" }));
  expect(screen.getByText("Work 8")).toBeTruthy();
});

it("keeps a work to the documents picked for it", async () => {
  const source = { id: "setting:docs", name: "docs", path: "/p/docs" };
  const scope = { sources: [source], truncated: false, job: {} };
  vi.spyOn(api, "knowledgeIndex").mockResolvedValue(
    { project: scope, everywhere: { ...scope, sources: [] } } as unknown as KnowledgeStatusView);
  const choose = vi.fn();
  const shown = (chosen: string[]) => <WorkBricksContext value={{ works: [], open: vi.fn(), sources: { chosen, choose, projectId: "p" } }}>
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
  render(<WorkBricksContext value={{ works: [], open: vi.fn(), sources: { chosen: ["project:docs"], choose, projectId: "p" } }}>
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
  vi.spyOn(api, "openRun").mockResolvedValue({ session_id: "s" } as Awaited<ReturnType<typeof api.openRun>>);
  const open = vi.fn(async () => undefined);
  render(<WorkSchedules work={review} projectId="p" openSession={open} onError={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "More for Friday" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Run now" }));
  expect((await screen.findByText("All")).tagName).toBe("STRONG");
  expect(act).toHaveBeenCalledWith("p", "a", "run", undefined);
  fireEvent.click(screen.getByRole("button", { name: "Open conversation" }));
  await waitFor(() => expect(open).toHaveBeenCalledWith("s"));
});

import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../../api";
import { t } from "../../../i18n";
import type { KnowledgeScopeView, KnowledgeSourceView, KnowledgeStatusView, RuntimeSetting } from "../../../types";
import { DialogHost } from "../../ui/dialogs";
import type { SectionContext } from "./entries";
import { SettingRow } from "./fields";
import { splitMatches } from "./knowledgeMatches";
import { KnowledgeSection } from "./KnowledgeSection";

const source = (extra: Partial<KnowledgeSourceView> = {}): KnowledgeSourceView => ({
  id: "setting:docs", kind: "path", name: "docs", path: "/p/docs", folder: true, fetched: null, size: null,
  state: "ready", reason: "", documents: 4, passages: 9, skipped_count: 0, ...extra,
});
const scope = (sources: KnowledgeSourceView[], job: Partial<KnowledgeScopeView["job"]> = {}): KnowledgeScopeView => ({
  sources, truncated: false, job: { running: false, done: 0, total: 0, error: "", ...job },
});
const status = (extra: Partial<KnowledgeStatusView> = {}): KnowledgeStatusView => ({
  enabled: true, search: "keyword", embedding: { model: "", problem: "" }, rerank: { model: "", problem: "", active: false },
  project: scope([source()]), everywhere: scope([]), ...extra,
});

function show({ models = ["sf/BAAI/bge-m3"], values = {} as Record<string, string>, projectId = "p" as string | null } = {}) {
  const save = vi.fn(async () => true);
  const openSection = vi.fn();
  const field = { save } as never;
  const item = (key: string) => ({
    key, value: values[key] ?? "", env_override: false, scopes: ["user"], env: [], project_value: null, user_value: values[key] ?? null,
    default: "", source: "user", kind: "str", choices: [], description: "",
  }) as unknown as RuntimeSetting;
  const ctx = {
    tr: t, projectId, openSection, field,
    row: (key: string, extra = {}) => ({ id: key, terms: "", node: <SettingRow item={item(key)} ctx={field} {...extra} /> }),
    runtime: {
      item,
      view: { models: { providers: [{ id: "sf", name: "SiliconFlow", status: "ready", key_set: true }], models: [], embedding_models: models, rerank_models: [] } },
    },
  } as unknown as SectionContext;
  render(<><KnowledgeSection ctx={ctx} /><DialogHost /></>);
  return { save, openSection };
}

beforeEach(() => { vi.spyOn(api, "knowledgeIndex").mockResolvedValue(status()); });
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });

describe("KnowledgeSection", () => {
  it("shows each source, with its state only when something is wrong", async () => {
    vi.mocked(api.knowledgeIndex).mockResolvedValue(status({ project: scope([
      source({ skipped_count: 1 }),
      source({ id: "upload:scan.pdf", kind: "file", name: "scan.pdf", path: "scan.pdf", folder: false, size: 2_500_000, state: "problem", reason: "no_text" }),
    ]) }));
    show();
    expect(await screen.findByText("4 documents")).toBeTruthy();
    expect(screen.getByText("2.5 MB")).toBeTruthy();
    expect(screen.getByText("No readable text")).toBeTruthy();
    expect(document.querySelectorAll(".knowledge-state")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(api.knowledgeIndex).toHaveBeenCalledTimes(2));
  });

  it("goes into a folder: its subfolders, a search, and what was left out by reason", async () => {
    const files = vi.spyOn(api, "knowledgeFiles").mockResolvedValue({
      documents: [{ path: "a.md", size: 12_000 }, { path: "zh/b.md", size: 900 }, { path: "zh/deep/c.md", size: 900 }],
      skipped: [{ path: "img/logo.png", reason: "binary" }, { path: "img/tour.mp4", reason: "binary" }, { path: "log.txt", reason: "too_large" }],
    });
    show();
    fireEvent.click(await screen.findByRole("button", { name: /^docs/ }));
    fireEvent.click(await screen.findByRole("button", { name: /^zh/ }));
    expect(files).toHaveBeenCalledWith("p", "project", "setting:docs");
    expect(screen.getByText("b.md")).toBeTruthy();
    expect(screen.queryByText("a.md")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "docs" }));
    fireEvent.change(screen.getByRole("searchbox", { name: "Find a file in docs" }), { target: { value: "c.md" } });
    expect(screen.getByText("zh/deep/c.md")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: /Left out/ }));
    expect(screen.getByText("logo.png")).toBeTruthy();
    expect(screen.queryByText("log.txt")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Over the size limit/ }));
    expect(screen.getByText("log.txt")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Back to Documents" }));
    expect(screen.getByRole("heading", { name: "Documents" })).toBeTruthy();
    expect(document.querySelector(".sub-crumb")).toBeNull();
  });

  it("follows the indexing until it is done", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(api.knowledgeIndex).mockResolvedValue(status({ project: scope([source({ state: "working" })], { running: true, done: 3, total: 8 }) }));
    const poll = vi.spyOn(api, "knowledgeStatus").mockResolvedValue(status());
    show();
    expect(await screen.findByText("Processing documents, 3 of 8")).toBeTruthy();
    await vi.advanceTimersByTimeAsync(1_000);
    expect(await screen.findByText("You can also drag files in here.")).toBeTruthy();
    expect(document.querySelector(".knowledge-state")).toBeNull();
    await vi.advanceTimersByTimeAsync(3_000);
    expect(poll).toHaveBeenCalledOnce();
  });

  it("uploads dropped files to the chosen place and says which one failed", async () => {
    const upload = vi.spyOn(api, "uploadKnowledge").mockImplementation(async (_project, _where, name) => {
      if (name === "b.pdf") throw new Error("b.pdf is larger than 30 MB.");
    });
    show();
    fireEvent.click(await screen.findByRole("radio", { name: "All projects" }));
    const files = [new File(["a"], "a.md"), new File(["b"], "b.pdf")];
    fireEvent.drop(screen.getByText("Drop files or folders here"), { dataTransfer: { items: [], files } });
    expect(await screen.findByText("b.pdf is larger than 30 MB.")).toBeTruthy();
    expect(upload.mock.calls.map((call) => call.slice(0, 3))).toEqual([["p", "everywhere", "a.md"], ["p", "everywhere", "b.pdf"]]);
    expect(api.knowledgeIndex).toHaveBeenCalledTimes(2);
  });

  it("removes a source after asking", async () => {
    const remove = vi.spyOn(api, "removeKnowledge").mockResolvedValue(status({ project: scope([]) }));
    show();
    fireEvent.click(await screen.findByRole("button", { name: "More for docs" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Remove" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Remove docs?" });
    expect(within(dialog).getByText(/The files stay where they are/)).toBeTruthy();
    fireEvent.click(within(dialog).getAllByRole("button").at(-1)!);
    await waitFor(() => expect(remove).toHaveBeenCalledWith("p", "project", "setting:docs"));
    expect(await screen.findByText("Drop files or folders here")).toBeTruthy();
  });

  it("has only the documents of all projects when no project is open", async () => {
    vi.mocked(api.knowledgeIndex).mockResolvedValue(status({ project: null }));
    show({ projectId: null });
    expect(await screen.findByRole("button", { name: /Found in every project of yours/ })).toBeTruthy();
    expect(screen.queryByRole("radio")).toBeNull();
  });

  it("turns vectors on, then lets the model be chosen, and remembers it while off", async () => {
    localStorage.clear();
    const models = ["sf/BAAI/bge-m3", "sf/Qwen/Embed-8B"];
    const { save } = show({ models });
    const name = "Knowledge embedding model";
    expect((await screen.findByRole("switch", { name: "Vectors" })).getAttribute("aria-checked")).toBe("false");
    expect(screen.queryByRole("button", { name })).toBeNull();
    fireEvent.click(screen.getByRole("switch", { name: "Vectors" }));
    expect(save).toHaveBeenCalledWith("knowledge.embedding_model", "sf/BAAI/bge-m3", "user");
    cleanup();
    const on = show({ models, values: { "knowledge.embedding_model": "sf/Qwen/Embed-8B" } });
    expect(await screen.findByText("Documents and questions go to SiliconFlow")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name }));
    expect(screen.queryByRole("menuitemradio", { name: "Not used" })).toBeNull();
    fireEvent.click(screen.getByRole("menuitemradio", { name: /BAAI\/bge-m3/ }));
    expect(on.save).toHaveBeenLastCalledWith("knowledge.embedding_model", "sf/BAAI/bge-m3", "user");
    fireEvent.click(screen.getByRole("switch", { name: "Vectors" }));
    expect(on.save).toHaveBeenLastCalledWith("knowledge.embedding_model", null, "user");
    cleanup();
    const again = show({ models });
    fireEvent.click(await screen.findByRole("switch", { name: "Vectors" }));
    expect(again.save).toHaveBeenCalledWith("knowledge.embedding_model", "sf/Qwen/Embed-8B", "user");
  });

  it("leads to the providers when none has a model for it", async () => {
    const { openSection } = show();
    fireEvent.click(await screen.findByRole("button", { name: "Add a model for this" }));
    expect(screen.queryByRole("switch", { name: "Rerank" })).toBeNull();
    expect(openSection).toHaveBeenCalledWith("models", "providers");
  });

  it("tries a search and shows how each passage was found", async () => {
    const search = vi.spyOn(api, "knowledgeSearch").mockResolvedValue({ mode: "hybrid", reranked: true, note: "", hits: [
      { content: "[page 3]\nRefunds take three days.", score: 1, source: "upload:rules.pdf", line: null, page: 3, chunk_index: 0, chunk_total: 1, methods: ["keyword", "vector"] },
    ] });
    show();
    fireEvent.change(await screen.findByRole("textbox", { name: "Try a search" }), { target: { value: "refunds" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText("rules.pdf · page 3")).toBeTruthy();
    expect(search).toHaveBeenCalledWith("p", "refunds");
    expect(document.querySelector("mark")?.textContent).toBe("Refunds");
    const hit = within(screen.getByText("rules.pdf · page 3").closest("li")!);
    expect(hit.getByText("Vectors")).toBeTruthy();
    expect(screen.getByText("Put in order by the rerank model.")).toBeTruthy();
    expect(screen.queryByText(/\[page 3\]/)).toBeNull();
  });
});

describe("splitMatches", () => {
  const marked = (text: string, query: string) =>
    splitMatches(text, query).filter(({ match }) => match).map(({ text: part }) => part);
  it("marks words from their start, and pairs of Chinese characters", () => {
    expect(marked("Deploys redeploy the app", "deploy a")).toEqual(["Deploy"]);
    expect(marked("退款会在 3 个工作日内到账", "退款要多久到账")).toEqual(["退款", "到账"]);
    expect(splitMatches("abc", "").map(({ text }) => text)).toEqual(["abc"]);
  });
});

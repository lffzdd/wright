import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../../api";
import type { KnowledgeScopeView, KnowledgeSourceView, KnowledgeStatusView } from "../../../types";
import { DialogHost } from "../../ui/dialogs";
import type { SectionContext } from "./entries";
import { splitMatches } from "./knowledgeMatches";
import { KnowledgeSection } from "./KnowledgeSection";

const source = (extra: Partial<KnowledgeSourceView> = {}): KnowledgeSourceView => ({
  id: "setting:docs", kind: "path", name: "docs", path: "/p/docs", folder: true, fetched: null, size: null,
  state: "ready", reason: "", documents: 4, passages: 9, skipped: [], skipped_count: 0, ...extra,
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
  const ctx = {
    projectId, openSection, field: { save },
    runtime: {
      item: (key: string) => ({ key, value: values[key] ?? "", env_override: false }),
      view: { models: { providers: [{ id: "sf", name: "SiliconFlow" }], embedding_models: models, rerank_models: [] } },
    },
  } as unknown as SectionContext;
  render(<><KnowledgeSection ctx={ctx} /><DialogHost /></>);
  return { save, openSection };
}

beforeEach(() => { vi.spyOn(api, "knowledgeIndex").mockResolvedValue(status()); });
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });

describe("KnowledgeSection", () => {
  it("shows each source with its state, and why files were left out", async () => {
    vi.mocked(api.knowledgeIndex).mockResolvedValue(status({ project: scope([
      source({ skipped: [{ path: "docs/logo.png", reason: "binary" }], skipped_count: 1 }),
      source({ id: "upload:scan.pdf", kind: "file", name: "scan.pdf", path: "scan.pdf", folder: false, size: 2_500_000, state: "problem", reason: "no_text" }),
    ]) }));
    show();
    expect(await screen.findByText("Folder · 4 documents")).toBeTruthy();
    expect(screen.getByText("PDF · 2.5 MB · copy")).toBeTruthy();
    expect(screen.getByText("No readable text")).toBeTruthy();
    expect(screen.getByText("1 files left out")).toBeTruthy();
    expect(screen.getByText("Not a document")).toBeTruthy();
  });

  it("follows the indexing until it is done", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(api.knowledgeIndex).mockResolvedValue(status({ project: scope([source({ state: "working" })], { running: true, done: 3, total: 8 }) }));
    const poll = vi.spyOn(api, "knowledgeStatus").mockResolvedValue(status());
    show();
    expect(await screen.findByText("Processing documents, 3 of 8")).toBeTruthy();
    await vi.advanceTimersByTimeAsync(1_000);
    expect(await screen.findByText("Ready")).toBeTruthy();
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
    expect(await screen.findByText(/Found in every project of yours/)).toBeTruthy();
    expect(screen.queryByRole("radio")).toBeNull();
  });

  it("turns vectors on with the first model and says where the text goes", async () => {
    const { save } = show();
    fireEvent.click(await screen.findByRole("switch", { name: "Vectors" }));
    expect(save).toHaveBeenCalledWith("knowledge.embedding_model", "sf/BAAI/bge-m3", "user");
    expect(screen.getByRole("switch", { name: "Rerank" }).hasAttribute("disabled")).toBe(true);
    cleanup();
    show({ values: { "knowledge.embedding_model": "sf/BAAI/bge-m3" } });
    expect(await screen.findByText("Documents and questions go to SiliconFlow")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Embedding model/ }).textContent).toContain("bge-m3 · SiliconFlow");
  });

  it("leads to the providers when none has a model for it", async () => {
    const { openSection } = show({ models: [] });
    fireEvent.click(await screen.findByRole("button", { name: "Add a provider" }));
    expect(openSection).toHaveBeenCalledWith("models");
  });

  it("tries a search and shows how each passage was found", async () => {
    const search = vi.spyOn(api, "knowledgeSearch").mockResolvedValue({ mode: "hybrid", reranked: false, note: "", hits: [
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

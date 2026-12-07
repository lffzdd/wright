import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../../../api";
import type { KnowledgeStatusView } from "../../../types";
import { KnowledgeStatusCard } from "./KnowledgeAndMemoryCards";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const status = (extra: Partial<KnowledgeStatusView> = {}): KnowledgeStatusView => ({
  enabled: true, ready: true, search: "hybrid",
  embedding: { model: "sf/bge-m3", problem: "", indexed: true },
  index: { path: "/state/k.sqlite3", exists: true, documents: 1, chunks: 2 },
  files: [
    { path: "docs/release.md", status: "indexed", chunks: 2 },
    { path: "docs/logo.png", status: "skipped", reason: "binary" },
  ],
  sources: [{ entry: "docs", path: "/p/docs", ok: true, reason: "" }],
  ...extra,
});

describe("KnowledgeStatusCard", () => {
  it("lists each file, rebuilds the index and runs a trial search", async () => {
    vi.spyOn(api, "knowledgeStatus").mockResolvedValue(status());
    const rebuild = vi.spyOn(api, "knowledgeRebuild").mockResolvedValue({
      report: { added: ["docs/release.md"], updated: [], removed: [], unchanged: 0, truncated: false }, status: status(),
    });
    const search = vi.spyOn(api, "knowledgeSearch").mockResolvedValue({
      mode: "hybrid", reranked: true, note: "",
      hits: [{ content: "Run make verify.", score: 0.0321, source: "docs/release.md", line: 3, chunk_index: 0, chunk_total: 2 }],
    });
    render(<KnowledgeStatusCard projectId="p" refreshKey="" />);
    expect(await screen.findByText(/Keyword and vector search/)).toBeTruthy();
    expect(screen.getByText("1 files indexed, 1 skipped")).toBeTruthy();
    expect(screen.getByText("Not text, skipped")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Rebuild index/ }));
    await waitFor(() => expect(rebuild).toHaveBeenCalledWith("p"));

    fireEvent.change(screen.getByRole("textbox", { name: "Search the index" }), { target: { value: "verify" } });
    fireEvent.click(screen.getByRole("button", { name: /^Search$/ }));
    await waitFor(() => expect(search).toHaveBeenCalledWith("p", "verify"));
    expect(await screen.findByText("docs/release.md:3")).toBeTruthy();
    expect(screen.getByText("0.0321")).toBeTruthy();
    expect(screen.getByText(/Reordered by the rerank model/)).toBeTruthy();
  });

  it("says why a configured embedding model is not in use", async () => {
    vi.spyOn(api, "knowledgeStatus").mockResolvedValue(status({
      search: "keyword", embedding: { model: "sf/bge-m3", problem: "Set SF_API_KEY to use SF.", indexed: false },
    }));
    render(<KnowledgeStatusCard projectId="p" refreshKey="" />);
    expect(await screen.findByText("Embedding model not in use: Set SF_API_KEY to use SF.")).toBeTruthy();
  });
});

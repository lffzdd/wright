import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ContextItem } from "../../types";
import { ContextRequestDialog } from "./ContextRequest";

afterEach(cleanup);

const item = (category: string, label: string, seq: number, turn?: number): ContextItem =>
  ({ id: `${category}:${label}`, label, category, seq, turn, tokens: 10, content: label });

const ITEMS = [
  item("system_prompt", "role", 0), item("skills", "catalog", 1), item("system_prompt", "project", 2),
  item("memory", "resident", 3),
  item("tool_schemas", "read", 4), { ...item("mcp_schemas", "github", 5), mcp: "github", count: 3 },
  item("tool_schemas", "knowledge_search", 6),
  item("user", "hello", 7, 0), item("assistant", "hi", 8, 0),
  item("user", "again", 9, 1), item("recalled_memory", "facts", 10), item("assistant", "sure", 11, 1),
];

async function open(section?: string) {
  const load = vi.fn().mockResolvedValue({
    items: ITEMS, tokens: 120, turns: [{ index: 0, label: "hello" }, { index: 1, label: "again" }],
  });
  render(<ContextRequestDialog load={load} label={(id) => id} section={section} onClose={vi.fn()} />);
  await waitFor(() => expect(document.querySelector(".ctx-request-toc-label")).not.toBeNull());
}
const rows = () => [...document.querySelectorAll("[data-anchor]")].map((row) => row.getAttribute("data-anchor"));

it("keeps the system prompt, the tools and each turn in one piece", async () => {
  await open();
  expect([...document.querySelectorAll(".ctx-request-toc-label")].map((entry) => entry.textContent))
    .toEqual(["system_prompt", "tool_schemas", "Turn 1 · hello", "Turn 2 · again"]);
});

it("lists the tools in the order they are sent, with the server of an MCP tool marked", async () => {
  await open("cat:tool_schemas");
  expect(rows()).toEqual(["tool_schemas:read", "mcp_schemas:github", "tool_schemas:knowledge_search"]);
  expect(screen.getAllByText("MCP")).toHaveLength(1);
});

it("shows recalled memory where it is put, between the message and the reply", async () => {
  await open("turn:1");
  expect(rows()).toEqual(["user:again", "recalled_memory:facts", "assistant:sure"]);
  expect(screen.getByLabelText("recalled_memory")).toBeTruthy();
});

it("opens the system prompt at the skills when asked for them", async () => {
  const seen: Array<string | null> = [];
  const real = Element.prototype.scrollIntoView;
  Element.prototype.scrollIntoView = function scrollIntoView() { seen.push(this.getAttribute("data-anchor")); };
  try {
    await open("cat:skills");
    await waitFor(() => expect(seen).toEqual(["skills:catalog"]));
    expect(rows()).toHaveLength(4);
  } finally {
    Element.prototype.scrollIntoView = real;
  }
});

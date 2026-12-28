import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setLocale } from "../../../i18n";
import { ImportCard } from "./ImportCard";

const item = (kind: string, title: string, patch = {}) => ({
  id: `${kind}:${title}`, kind, title, detail: "", present: false, project: "", updated_at: null, ...patch,
});
const PREVIEW = {
  tool: "claude", name: "Claude Code",
  items: [
    item("mcp", "docs"), item("mcp", "db"), item("skills", "release", { present: true }),
    item("sessions", "Fix the cart", { project: "/code/shop" }),
  ],
  left_out: [{ what: "model", reason: "own_choice", detail: "" }],
};
const fetcher = vi.fn();
const reply = (body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { headers: { "content-type": "application/json" } }));

beforeEach(() => { setLocale("en"); fetcher.mockReset(); vi.stubGlobal("fetch", fetcher); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it("imports only what stays ticked, and names what failed", async () => {
  fetcher.mockImplementation((url: string, init?: RequestInit) => {
    if (init?.method === "POST") return reply({ imported: [item("mcp", "db")], failed: [{ ...item("sessions", "Fix the cart"), error: "broken file" }] });
    return reply(url.endsWith("/claude") ? PREVIEW : { tools: [{ key: "claude", name: "Claude Code" }] });
  });
  const imported = vi.fn();
  render(<ImportCard projectId="p1" onImported={imported} />);
  fireEvent.click(await screen.findByRole("button", { name: "Choose what to import" }));
  await screen.findByRole("dialog", { name: "From Claude Code" });
  expect(screen.queryByText("release")).toBeNull();
  expect(screen.getByText("1 more are in Wright already.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /MCP servers/ }));
  fireEvent.click(screen.getByRole("checkbox", { name: /docs/ }));
  expect((screen.getByRole("checkbox", { name: "MCP servers" }) as HTMLInputElement).indeterminate).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Import 2" }));
  expect((await screen.findByRole("alert")).textContent).toContain("Fix the cart: broken file");
  const [url, init] = fetcher.mock.calls.find(([, options]) => options?.method === "POST")!;
  expect(url).toBe("/api/v1/workspaces/p1/settings/import/claude");
  expect(JSON.parse(init.body)).toEqual({ items: ["mcp:db", "sessions:Fix the cart"] });
  expect(imported).toHaveBeenCalledOnce();
});

it("says so when there is nothing to import from", async () => {
  fetcher.mockImplementation(() => reply({ tools: [] }));
  render(<ImportCard projectId={null} onImported={vi.fn()} />);
  await waitFor(() => expect(screen.getByText(/Neither Claude Code nor Codex/)).toBeTruthy());
});

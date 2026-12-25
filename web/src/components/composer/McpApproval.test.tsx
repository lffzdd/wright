import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { McpConfigView, McpServerView, ViewState } from "../../types";
import { ProjectMcpApproval, SessionMcpApproval } from "./McpApproval";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const server = (name: string, reason: string): McpServerView => ({
  name, status: reason ? "untrusted" : "connected", reason, tool_count: 0, summary: `npx ${name}`,
});
const view = (...servers: McpServerView[]) => ({ session: { session_id: "s" }, mcp_servers: servers }) as unknown as ViewState;

it("shows what each new server runs and sends one answer for all of them", async () => {
  const trust = vi.spyOn(api, "trustMcpServer").mockResolvedValue({});
  render(<SessionMcpApproval state={view(server("a", "unasked"), server("b", "unasked"), server("c", "rejected"), server("d", ""))} />);
  expect(screen.getByText("a: npx a")).toBeTruthy();
  expect(screen.queryByText(/npx c|npx d/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Start" }));
  await waitFor(() => expect(trust.mock.calls).toEqual([["s", "a", true], ["s", "b", true]]));
});

it("is gone once every server has an answer", () => {
  const { container } = render(<SessionMcpApproval state={view(server("c", "rejected"), server("d", ""))} />);
  expect(container.innerHTML).toBe("");
});

it("reports an answer that was not saved", async () => {
  vi.spyOn(api, "trustMcpServer").mockRejectedValue(new Error("disk full"));
  render(<SessionMcpApproval state={view(server("a", "unasked"))} />);
  fireEvent.click(screen.getByRole("button", { name: "Don't start" }));
  expect((await screen.findByRole("alert")).textContent).toBe("disk full");
});

it("asks before the session exists, from the project's files", async () => {
  const row = { name: "a", scope: "project", summary: "npx a", problem: null, enabled: true };
  const config = (approval: string) => ({
    servers: [{ ...row, approval }, { ...row, name: "off", enabled: false, approval: "unasked" }],
  }) as unknown as McpConfigView;
  vi.spyOn(api, "mcpConfig").mockResolvedValue(config("unasked"));
  const approve = vi.spyOn(api, "approveMcpServer").mockResolvedValue(config("approved"));
  render(<ProjectMcpApproval projectId="p" />);
  fireEvent.click(await screen.findByRole("button", { name: "Start" }));
  await waitFor(() => expect(screen.queryByRole("button")).toBeNull());
  expect(approve.mock.calls).toEqual([["p", "a", true]]);
});

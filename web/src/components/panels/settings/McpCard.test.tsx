import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../../api";
import type { McpConfigView, McpListing, McpServerRow, PluginRow } from "../../../types";
import { McpCard } from "./McpCard";
import { PluginMarket } from "./PluginMarket";
import { formFor, nameFor, whereItIs } from "./mcpListing";
import type { BlocksState } from "./blocks/useBlocks";
import type { McpConfigState } from "./resources";
import type { PluginInstall } from "./usePluginInstall";

const row = (patch: Partial<McpServerRow>): McpServerRow => ({
  name: "docs", scope: "user", transport: "http", command: "", args: [], url: "", env: [], headers: [], enabled: true,
  problem: null, shadowed: false, active: true, ...patch,
} as McpServerRow);
const plugin = (patch: Partial<PluginRow>) => ({ name: "p", enabled: true, mcp_servers: [], programs: [], ...patch }) as PluginRow;
const listing = (patch: Partial<McpListing>): McpListing => ({
  id: "com.example/notes", title: "Notes", publisher: "example.com", description: "Notes for all", website: "",
  transport: "http", url: "https://example.com/mcp", command: "", args: [], env: {}, headers: {}, inputs: [], ...patch,
});
const question = (patch: Partial<McpListing["inputs"][0]>) =>
  ({ name: "x", description: "", required: false, secret: false, default: "", choices: [], ...patch });

function mcpState(servers: McpServerRow[]) {
  const save = vi.fn<McpConfigState["save"]>().mockResolvedValue(true);
  const data = { project_trusted: false, files: {}, servers } as unknown as McpConfigView;
  return { save, mcp: { data, error: "", save, check: vi.fn() } as unknown as McpConfigState };
}

/** Where servers are found: beside the plugins. */
function market(servers: McpServerRow[] = [], plugins: PluginRow[] = []) {
  const { save, mcp } = mcpState(servers);
  vi.spyOn(api, "marketplaces").mockResolvedValue({ marketplaces: [] });
  const added = vi.fn();
  render(<PluginMarket install={{ shown: null, busy: "" } as unknown as PluginInstall} plugins={plugins}
    servers={{ mcp, keysGoTo: "keychain", onAdded: added }} />);
  return { save, added };
}

beforeEach(() => localStorage.setItem("wright.locale", "en"));
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("the MCP page", () => {
  it("adds a well-known server with its key kept out of the file", async () => {
    const { save, added } = market();
    fireEvent.click(screen.getByRole("button", { name: "Add GitHub" }));
    const add = screen.getByRole<HTMLButtonElement>("button", { name: "Add" });
    expect(add.disabled).toBe(true);
    screen.getByText("Kept in the system keychain.");
    fireEvent.change(screen.getByLabelText(/^Access token/), { target: { value: " abc " } });
    fireEvent.click(add);
    await waitFor(() => expect(save).toHaveBeenCalledWith("github", {
      scope: "user", transport: "http", url: "https://api.githubcopilot.com/mcp/",
      headers: { Authorization: "Bearer abc" }, secret: ["Authorization"],
    }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(added).toHaveBeenCalledWith({ scope: "user", name: "github" });
  });

  it("does not replace another server of the same name", () => {
    const { save } = market([row({ name: "notion", url: "https://elsewhere.test/mcp" })]);
    fireEvent.click(screen.getByRole("button", { name: "Add Notion" }));
    screen.getByText("A server with this name exists already.");
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Add" }).disabled).toBe(true);
    expect(save).not.toHaveBeenCalled();
  });

  it("shows what plugins bring, and does not offer it again", () => {
    const plugins = [plugin({ name: "context7", mcp_servers: ["context7"], programs: ["MCP server context7: https://mcp.context7.com/mcp"] })];
    const open = vi.fn();
    render(<McpCard mcp={mcpState([]).mcp} plugins={plugins} blocks={{ view: { blocks: [] } } as unknown as BlocksState}
      onOpen={vi.fn()} onOpenPlugin={open} />);
    screen.getByText("From the plugin context7");
    fireEvent.click(screen.getByRole("button", { name: "context7" }));
    expect(open).toHaveBeenCalledExactlyOnceWith("context7");
    market([], plugins);
    expect(screen.getByText("From a plugin")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Add Context7" })).toBeNull();
  });

  it("lists the registry apart from the well-known ones", async () => {
    const search = vi.spyOn(api, "searchMcpRegistry").mockResolvedValue({ servers: [
      listing({ title: "Notion Helper" }), listing({ id: "a/n", title: "Copy", url: "https://mcp.notion.com/mcp/" }),
    ] });
    market();
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "notion" } });
    await screen.findByText("Notion Helper");
    expect(search).toHaveBeenCalledExactlyOnceWith("notion");
    screen.getByText("Results from the registry");
    expect(screen.queryByText("Copy")).toBeNull();
    expect(screen.queryByText("GitHub")).toBeNull();
  });

  it("says why the registry could not be searched", async () => {
    vi.spyOn(api, "searchMcpRegistry").mockRejectedValue(new Error("offline"));
    market();
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "zzz" } });
    expect((await screen.findByRole("alert")).textContent).toBe("offline");
  });
});

describe("a listing", () => {
  it("leaves out what was not answered, with its option", () => {
    const local = listing({
      transport: "stdio", url: "", command: "npx", args: [["-y"], ["@a/b@1.0"], ["--root", "{{0}}"], ["{{1}}"]],
      env: { KEY: "{{2}}", MODE: "fast" }, inputs: [question({}), question({}), question({ secret: true })],
    });
    expect(formFor(local, ["", "/tmp", ""])).toEqual({
      scope: "user", transport: "stdio", command: "npx", args: ["-y", "@a/b@1.0", "/tmp"], env: { MODE: "fast" }, secret: [],
    });
  });

  it("is recognised in another version, and under another name", () => {
    const local = listing({ transport: "stdio", url: "", command: "npx", args: [["-y"], ["@a/b@1.0"]] });
    expect(whereItIs(local, [row({ args: ["-y", "@a/b@latest"] })], [])).toBe("added");
    expect(whereItIs(local, [row({ args: ["-y", "@a/bc"] })], [])).toBeNull();
    expect(whereItIs(listing({}), [], [plugin({ enabled: false, programs: ["MCP server n: https://example.com/mcp"] })])).toBeNull();
    expect(nameFor(listing({ id: "io.github.ann/my notes!" }))).toBe("my-notes");
  });
});

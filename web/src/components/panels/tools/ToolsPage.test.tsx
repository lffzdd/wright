import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../../api";
import { setLocale } from "../../../i18n";
import type {
  McpConfigView, PluginRow, RuntimeSettingsView, SkillFileRow, SkillFileView,
} from "../../../types";
import * as dialogs from "../../ui/dialogs";
import type { ToolsTab } from "../settings/entries";
import { ToolsPage, type ToolsHost, type ToolsPlace } from "./ToolsPage";

beforeEach(() => setLocale("en"));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const mcp = (servers: McpConfigView["servers"] = []): McpConfigView => ({
  project_trusted: false, files: { user: { path: "/home/me/.wright/mcp.json", error: null } }, servers,
});
const skill = (id: string, scope: SkillFileRow["scope"], more: Partial<SkillFileRow> = {}): SkillFileRow => ({
  id, scope, description: `About ${id}`, enabled: true, off_here: false, shadowed: false, error: "", ...more,
});
const file = (id: string, scope: SkillFileRow["scope"], more: Partial<SkillFileView> = {}): SkillFileView => ({
  id, scope, text: "old text", revision: "r1", path: `/skills/${id}/SKILL.md`, files: [], file_count: 0, ...more,
});
const plugin = (patch: Partial<PluginRow> = {}): PluginRow => ({
  name: "release", version: "1.0", description: "Ship it", enabled: true, source: "me/release", commit: "abc", ref: "",
  about: { "release:notes": "Write release notes" }, skills: ["release:notes"], agents: [], mcp_servers: [],
  language_servers: [], commands: [], programs: [], unsupported_hooks: [], problems: [], ...patch,
});
const web = { id: "web", group: "online", tokens: 9, needs: "", tools: [
  { name: "web_search", tokens: 320, off: "" }, { name: "web_fetch", tokens: 0, off: "" }] };
const provider = {
  key: "tools.web_search", kind: "choice", choices: ["auto", "tavily", "brave", "off"], minimum: null, description: "",
  default: "auto", value: "brave", source: "user", user_value: "brave", project_value: null, env: [], env_override: false,
  scopes: ["user"],
};
const runtime = {
  paths: { user: "/home/me/.wright/settings.json" }, settings: [provider], warnings: [], environment: [],
} as unknown as RuntimeSettingsView;

type Call = { url: string; method: string; body: unknown };

/** Each resource answers a read with its first response and each write with the next one. */
function stubServer({ mcp: servers = [mcp()], mcpCheck = [], skills = [], plugins = [] }: {
  mcp?: McpConfigView[]; skills?: SkillFileRow[]; plugins?: PluginRow[];
  mcpCheck?: Array<{ status: string; tool_count: number; log: string[]; error?: string }>;
} = {}) {
  const calls: Call[] = [];
  let [written, checked] = [0, 0];
  const now = skills.filter((row) => !row.shadowed && !row.error);
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(String(init.body)) as Record<string, unknown> : undefined;
    calls.push({ url, method, body });
    const answer = (): unknown => {
      if (url.includes("/check")) {
        return mcpCheck[Math.min(checked++, mcpCheck.length - 1)] ?? { status: "connected", tool_count: 3, log: [] };
      }
      if (url.includes("/settings/mcp")) {
        written += method === "GET" ? 0 : 1;
        return servers[Math.min(written, servers.length - 1)];
      }
      if (url.includes("/settings/skills")) {
        const row = now.find(({ id }) => url.endsWith(`/skills/${id}`));
        if (row && body) Object.assign(row, { enabled: body.enabled, off_here: !body.enabled && body.here });
        return { skills: now.map((item) => ({ ...item, name: item.id })), errors: [], locked: false };
      }
      if (url.includes("/marketplaces")) return { marketplaces: [] };
      if (url.includes("/settings/plugins")) return { plugins };
      if (url.includes("/settings/secrets")) return { path: "", secrets: [] };
      if (url.includes("/settings/permissions")) return { mode: "default", modes: [], rules: [] };
      if (url.includes("/blocks")) return { blocks: [web], on: ["web"] };
      if (url.endsWith("/workspaces/ws/skills")) return { skills, errors: [] };
      return runtime;
    };
    return Response.json(answer());
  }));
  return calls;
}

const writes = (calls: Call[]) => calls.filter((call) => call.method !== "GET");

function Page({ start, projectId, liveMcp }: {
  start: ToolsPlace; projectId: string | null; liveMcp?: ToolsHost["liveMcp"];
}) {
  const [place, setPlace] = useState(start);
  return <ToolsPage place={place} onPlace={setPlace} liveMcp={liveMcp} settingsShown={false} defaultModel=""
    onRuntimeSaved={() => undefined}
    projectId={projectId} railToggle={null} onBack={() => undefined} />;
}
const page = (tab: ToolsTab, projectId: string | null = null, liveMcp?: ToolsHost["liveMcp"], group?: string) => (
  render(<Page start={{ tab, group, visit: 0 }} projectId={projectId} liveMcp={liveMcp} />));
const back = () => fireEvent.click(screen.getByRole("button", { name: "Tools" }));

describe("the built-in tab", () => {
  it("unfolds the group that was asked for, with what each tool takes and its settings", async () => {
    const calls = stubServer();
    page("tools", null, undefined, "web");
    expect((await screen.findByText("320")).getAttribute("data-tip")).toBe("About 320 tokens in every request");
    expect(screen.getByText("On demand")).toBeTruthy();
    const search = await screen.findByRole("button", { name: "Search provider" });
    expect(search.textContent).toBe("Brave");
    // Only the user can set it, and the default is one of the choices, so there is no menu beside it.
    expect(screen.queryByRole("button", { name: "More for Search provider" })).toBeNull();
    fireEvent.click(search);
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Automatic" }));
    await waitFor(() => expect(writes(calls).map((call) => call.body)).toEqual([
      { scope: "user", key: "tools.web_search", value: null }]));
  });
});

describe("the Skills tab", () => {
  it("turns a skill off everywhere, or in this project only from its menu", async () => {
    const calls = stubServer({ skills: [skill("lint", "user"), skill("notes", "builtin"), skill("own", "project")] });
    page("skills", "ws");
    const lint = () => screen.getByRole("switch", { name: "Turn lint on or off" });
    await screen.findByRole("region", { name: "Yours" });
    fireEvent.click(lint());
    await waitFor(() => expect(lint().getAttribute("aria-checked")).toBe("false"));
    expect(screen.queryByText("Off in this project")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Actions for notes" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Turn off in this project only" }));
    await screen.findByText("Off in this project");
    expect(writes(calls).map((call) => call.body)).toEqual([
      { enabled: false, here: false }, { enabled: false, here: true }]);
    // No other project has this one, so there is nothing to choose.
    fireEvent.click(screen.getByRole("button", { name: "Actions for own" }));
    expect(screen.queryByRole("menuitem", { name: "Turn off in this project only" })).toBeNull();
  });

  it("edits a skill that does not load, and has no switch for it", async () => {
    stubServer({ skills: [skill("broken", "user", { error: "name must match" })] });
    vi.spyOn(api, "skillFile").mockResolvedValue(file("broken", "user", { files: ["a.md"], file_count: 1 }));
    const save = vi.spyOn(api, "saveSkillFile").mockResolvedValue(file("broken", "user", { text: "new text", revision: "r2" }));
    page("skills", "ws");
    fireEvent.click(await screen.findByRole("button", { name: "Open broken" }));
    expect(screen.queryByRole("switch")).toBeNull();
    fireEvent.change(await screen.findByRole("textbox"), { target: { value: "new text" } });
    expect(screen.getByText(/a\.md/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Save skill" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Back" })).toBeTruthy());
    expect(save).toHaveBeenCalledWith("ws", "broken", { scope: "user", text: "new text", expected_revision: "r1" });
  });

  it("keeps the text when saving fails, and asks before it is thrown away", async () => {
    stubServer({ skills: [skill("notes", "project")] });
    vi.spyOn(api, "skillFile").mockResolvedValue(file("notes", "project"));
    vi.spyOn(api, "saveSkillFile").mockRejectedValue(new Error("the skill changed on disk; open it again"));
    const confirm = vi.spyOn(dialogs, "confirmDialog").mockResolvedValue(false);
    page("skills", "ws");
    fireEvent.click(await screen.findByRole("button", { name: "Open notes" }));
    fireEvent.change(await screen.findByRole("textbox"), { target: { value: "mine" } });
    fireEvent.click(screen.getByRole("button", { name: "Save skill" }));
    expect((await screen.findByRole("alert")).textContent).toContain("changed on disk");
    back();
    await waitFor(() => expect(confirm).toHaveBeenCalled());
    expect(screen.getByRole<HTMLTextAreaElement>("textbox").value).toBe("mine");
    confirm.mockResolvedValue(true);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByRole("switch", { name: "Turn notes on or off" })).toBeTruthy();
  });

  it("copies a built-in skill to change it", async () => {
    stubServer({ skills: [skill("commit", "builtin")] });
    vi.spyOn(api, "skillFile").mockResolvedValue(file("commit", "builtin"));
    const save = vi.spyOn(api, "saveSkillFile").mockResolvedValue(file("commit", "user"));
    page("skills", "ws");
    fireEvent.click(await screen.findByRole("button", { name: "Open commit" }));
    expect((await screen.findByRole<HTMLTextAreaElement>("textbox")).readOnly).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Copy and customize" }));
    await waitFor(() => expect(screen.getByRole<HTMLTextAreaElement>("textbox").readOnly).toBe(false));
    expect(save).toHaveBeenCalledWith("ws", "commit", { scope: "user", text: "old text", expected_revision: undefined });
  });

  it("requires a name and instructions for a new one, which needs a project", async () => {
    stubServer();
    page("skills", "ws");
    fireEvent.click(await screen.findByRole("button", { name: "New skill" }));
    fireEvent.click(screen.getByRole("button", { name: "Save skill" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Name, when to use it and instructions are required.");
    cleanup();
    page("skills");
    await screen.findByText(/^No skills/);
    expect(screen.queryByRole("button", { name: "New skill" })).toBeNull();
  });
});

describe("the Plugins tab", () => {
  it("shows an installed plugin up close, and goes back to the list", async () => {
    stubServer({ plugins: [plugin({ unsupported_hooks: ["Setup: Wright has no such event"], problems: ["skill x: the text is empty"] })] });
    page("plugins");
    fireEvent.click(await screen.findByRole("button", { name: "release" }));
    expect(screen.getByText("Write release notes")).toBeTruthy();
    expect(screen.getByText(/Setup: Wright has no such event/)).toBeTruthy();
    expect(screen.getByText("Not used: skill x: the text is empty")).toBeTruthy();
    expect(screen.queryByRole("tab", { name: "Plugins" })).toBeNull();
    back();
    await waitFor(() => expect(screen.getByRole("tab", { name: "Plugins" }).getAttribute("aria-selected")).toBe("true"));
    expect(screen.queryByText("Write release notes")).toBeNull();
  });
});

describe("the MCP tab", () => {
  it("adds a server without echoing its values, and tries it out", async () => {
    const saved = mcp([{
      name: "docs", scope: "user", transport: "stdio", command: "npx", args: ["docs"], url: "", env: ["TOKEN"], headers: [],
      problem: null, shadowed: false, active: true,
    }]);
    const calls = stubServer({ mcp: [mcp(), saved] });
    page("mcp");
    fireEvent.click(await screen.findByRole("button", { name: "Add server" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "docs" } });
    fireEvent.change(screen.getByLabelText("Command and arguments, one per line"), { target: { value: "npx\ndocs" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    const pairName = screen.getAllByRole("textbox", { name: "Name" }).at(-1) as HTMLElement;
    fireEvent.change(pairName, { target: { value: "TOKEN" } });
    fireEvent.change(screen.getByLabelText("Value for TOKEN"), { target: { value: "t0ken" } });
    fireEvent.click(screen.getByRole("button", { name: "Save server" }));
    expect(await screen.findByText("Stored values: TOKEN")).toBeTruthy();
    expect(await screen.findByText("Connected · 3 tools")).toBeTruthy();
    expect(document.body.textContent).not.toContain("t0ken");
    expect(writes(calls)).toEqual([
      { url: "/api/v1/settings/mcp/docs", method: "PUT", body: { scope: "user", transport: "stdio", command: "npx", args: ["docs"], env: { TOKEN: "t0ken" } } },
      { url: "/api/v1/settings/mcp/user/docs/check?authenticate=false", method: "POST", body: undefined },
    ]);
  });

  it("keeps unchecked MCP cards calm and reveals Retry or Authorize only when needed", async () => {
    const servers = mcp([
      {
        name: "linear", scope: "user", transport: "sse", command: "", args: [], url: "https://mcp.linear.app/sse",
        env: [], headers: [], enabled: true, problem: null, shadowed: false, active: true,
      },
      {
        name: "sentry", scope: "user", transport: "http", command: "", args: [], url: "https://mcp.sentry.dev/mcp",
        env: [], headers: [], enabled: true, problem: null, shadowed: false, active: true,
      },
    ]);
    stubServer({
      mcp: [servers],
      mcpCheck: [
        { status: "failed", tool_count: 0, log: ["failed"], error: "Connection timed out (15s)" },
        { status: "auth_required", tool_count: 0, log: ["auth_required"], error: "HTTP 401" },
      ],
    });
    page("mcp");
    expect(await screen.findAllByText("Enabled · connects in new sessions")).toHaveLength(2);
    expect(screen.queryByRole("button", { name: "Check connection" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Actions for linear" }));
    const menu = screen.getByRole("menu");
    expect(within(menu).getByText("linear")).toBeTruthy();
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Check connection" }));
    expect(await screen.findByText("Connection failed · Connection timed out (15s)")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Actions for sentry" }));
    fireEvent.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: "Check connection" }));
    expect(await screen.findByText("Authorization required · Sign in to use")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Authorize" })).toBeTruthy();
  });

  it("connects the open session again once a failed server passes its check", async () => {
    const row = {
      name: "docs", scope: "user" as const, transport: "stdio" as const, command: "npx", args: [], url: "",
      env: [], headers: [], enabled: true, problem: null, shadowed: false, active: true,
    };
    const calls = stubServer({ mcp: [mcp([row])], mcpCheck: [
      { status: "failed", tool_count: 0, log: [], error: "exited with code 1" },
      { status: "connected", tool_count: 3, log: [] },
    ] });
    page("mcp", null, { id: "live", servers: [{ name: "docs", status: "failed", tool_count: 0, error: "exited with code 1" }] });
    const reconnects = () => writes(calls).filter((item) => item.url.includes("/sessions/")).map((item) => item.url);
    const retry = await screen.findByRole("button", { name: "Retry" });
    fireEvent.click(retry);
    await waitFor(() => expect(writes(calls)).toHaveLength(1));
    await screen.findByRole("button", { name: "Retry" });
    expect(reconnects()).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(reconnects()).toEqual(["/api/v1/sessions/live/mcp/docs/reconnect"]));
  });

  it("asks about a server the repository brings along and keeps the answer", async () => {
    const waiting = mcp([{
      name: "repo", scope: "project", transport: "http", command: "", args: [], url: "https://mcp.test/",
      env: [], headers: [], enabled: true, problem: null, shadowed: false, active: false, approval: "unasked",
    }]);
    const calls = stubServer({ mcp: [waiting] });
    page("mcp", "ws");
    fireEvent.click(await screen.findByRole("button", { name: "Start" }));
    await vi.waitFor(() => expect(calls.filter((call) => call.url.endsWith("/mcp/repo/trust")).map((call) => call.body))
      .toEqual([{ approved: true }]));
  });
});

it("toggles an MCP server persistently without a live session", async () => {
  const on = mcp([{
    name: "docs", scope: "user", transport: "stdio", command: "npx", args: ["docs"], url: "",
    env: [], headers: [], enabled: true, problem: null, shadowed: false, active: true,
  }]);
  const off = mcp([{
    name: "docs", scope: "user", transport: "stdio", command: "npx", args: ["docs"], url: "",
    env: [], headers: [], enabled: false, problem: null, shadowed: false, active: true,
  }]);
  const calls = stubServer({ mcp: [on, off] });
  const { container } = page("mcp");
  const toggle = await screen.findByRole("switch", { name: "Enable docs" });
  expect(toggle.getAttribute("aria-checked")).toBe("true");
  fireEvent.click(toggle);
  expect(await screen.findByText("Disabled")).toBeTruthy();
  expect(container.querySelector(".mcp-server.off")).toBeTruthy();
  expect(writes(calls)).toEqual([
    { url: "/api/v1/settings/mcp/user/docs/enabled", method: "PUT", body: { enabled: false } },
  ]);
});

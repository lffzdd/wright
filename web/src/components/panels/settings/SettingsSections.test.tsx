import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setLocale } from "../../../i18n";
import type {
  KnowledgeStatusView,
  McpConfigView,
  PermissionDefaultsView,
  RuntimeSetting,
  RuntimeSettingsView,
  SecretsView,
} from "../../../types";
import { SettingsPage } from "../SettingsPage";
import { shortPath } from "./AdvancedDetails";

const setting = (key: string, patch: Partial<RuntimeSetting> = {}): RuntimeSetting => ({
  key, kind: "str", choices: [], minimum: null, description: `${key} description`,
  default: "", value: "", source: "default", user_value: null, project_value: null,
  env: [], env_override: false, env_set: null, scopes: ["user"], ...patch,
});

function baseView(overrides: Record<string, Partial<RuntimeSetting>> = {}, envActive = false): RuntimeSettingsView {
  const items = [
    setting("llm.model", { scopes: ["user", "project"] }),
    setting("llm.auto_compact", { kind: "bool", default: true, value: true }),
    setting("llm.compact_threshold", {
      kind: "choice", default: "75", value: "75", choices: ["50", "75", "95"],
    }),
    setting("llm.context_limit", { kind: "int", default: 0, value: 0, scopes: ["user", "project"] }),
    setting("llm.context_limits", { kind: "list", default: [], value: [], scopes: ["user", "project"] }),
    setting("llm.prices", { kind: "list", default: [], value: [] }),
    setting("llm.model_list_refresh_hours", { kind: "int", default: 24, value: 24 }),
    setting("memory.enabled", { kind: "bool", default: true, value: true }),
    setting("memory.recall", { kind: "bool", default: true, value: true }),
    setting("memory.auto_extract", { kind: "bool", default: true, value: true }),
    setting("memory.embedding_model"),
    setting("knowledge.enabled", { kind: "bool", default: false, value: false }),
    setting("knowledge.paths", { kind: "list", default: ["docs", "README.md"], value: ["docs", "README.md"] }),
    setting("knowledge.reranker", { kind: "bool", default: false, value: false }),
    setting("knowledge.rag_dir", { kind: "path" }),
    setting("knowledge.index", { kind: "path" }),
    setting("sandbox.default_execution", { kind: "choice", default: "sandbox", value: "sandbox", choices: ["sandbox", "host"] }),
    setting("sandbox.egress", { kind: "choice", default: "proxy", value: "proxy", choices: ["proxy", "legacy"] }),
    setting("mcp.trust_project", { kind: "bool", default: false, value: false }),
    setting("logging.level", { kind: "choice", default: "WARNING", value: "WARNING", choices: ["DEBUG", "INFO", "WARNING"] }),
  ].map((item) => ({ ...item, ...overrides[item.key] }));
  return {
    app: { version: "0.1.0", platform: "macOS (arm64)" },
    paths: { user: "/home/.wright/settings.json", project: "/project/.wright/settings.json" },
    settings: items,
    warnings: [],
    environment: [
      { name: "WRIGHT_HOME", value: envActive ? "/custom/.wright" : null, description: "State dir" },
      { name: "WRIGHT_MEMORY_DIR", value: null, description: "Memory dir" },
    ],
  };
}

const idle = { running: false, done: 0, total: 0, error: "" };
const knowledge: KnowledgeStatusView = {
  enabled: true, search: "keyword", embedding: { model: "", problem: "" }, rerank: { model: "", problem: "", active: false },
  project: { truncated: false, job: idle, sources: [{
    id: "setting:docs", kind: "path", name: "docs", path: "/repo/docs", folder: true, fetched: null, size: null,
    state: "ready", reason: "", documents: 3, passages: 12, skipped_count: 0,
  }] },
  everywhere: { truncated: false, job: idle, sources: [] },
};

type Call = { url: string; method: string; body?: unknown };

function stubApi({
  settings = baseView(),
  permissions = {},
}: {
  permissions?: Partial<PermissionDefaultsView>;
  settings?: RuntimeSettingsView;
} = {}) {
  const calls: Call[] = [];
  const secretsPayload: SecretsView = {
    path: "/home/.wright/.env",
    secrets: [{ name: "SILICONFLOW_API_KEY", group: "knowledge", source: "file" }],
  };
  const permsPayload: PermissionDefaultsView = {
    mode: "default", modes: ["default"], path: "/home/.wright/permission_settings.json",
    project_path: "/home/.wright/projects/p1/permissions.json", project: true, rules: [],
    ...permissions,
  };
  const mcpPayload: McpConfigView = {
    project_trusted: false,
    files: { user: { path: "/home/.wright/mcp.json", error: null } },
    servers: [],
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method, body });
    let response: unknown = settings;
    if (url.includes("/settings/secrets")) response = secretsPayload;
    else if (url.includes("/settings/permissions")) response = permsPayload;
    else if (url.includes("/settings/skills")) response = { skills: [], errors: [], locked: false };
    else if (url.includes("/settings/mcp")) response = mcpPayload;
    else if (url.includes("/settings/hooks/project")) response = { status: "none", files: [], hooks: [], problems: [] };
    else if (url.includes("/settings/hooks")) response = { path: "", error: null, hooks: [] };
    else if (url.includes("/settings/files/") && url.endsWith("/open")) response = { key: "keys", opened: "file" };
    else if (url.includes("/settings/files/")) {
      response = { key: "keys", path: "/home/.wright/.env", exists: true, masked: true,
        text: "OPENAI_API_KEY=••••••••1234\n", truncated: false };
    }
    else if (url.includes("/settings/knowledge/")) {
      response = knowledge;
    }
    else if (url.includes("/settings/providers")) response = { id: "siliconflow", name: "SiliconFlow", status: "ready" };
    else if (url.includes("/settings/configuration")) {
      const op = (body as { operation?: string } | undefined)?.operation;
      response = op === "export"
        ? { version: 1, categories: { settings: {} } }
        : { revision: "rev-1", files: [], changes: [], applied: false };
    }
    return new Response(JSON.stringify(response), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
  return calls;
}

const openSection = (name: string) =>
  fireEvent.click(within(screen.getByRole("navigation")).getByRole("tab", { name }));

beforeEach(() => setLocale("en"));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); setLocale("en"); });

it("shows the documents once the knowledge base is on", async () => {
  stubApi({ settings: baseView({ "knowledge.enabled": { value: true, user_value: true, source: "user" } }) });
  const { container } = render(<SettingsPage theme="light" inspectorOpen save={async () => undefined} projectId="ws" />);
  openSection("Knowledge");

  expect(await screen.findByText("3 documents")).toBeTruthy();
  expect(screen.getByRole("switch", { name: "Knowledge base" }).getAttribute("aria-checked")).toBe("true");
  expect(container.querySelector('[data-setting="knowledge.paths"]')).toBeNull();
});

it("shows what is remembered in the memory section, and keeps it there while memory is off", async () => {
  stubApi({ settings: baseView({ "memory.enabled": { value: false, user_value: false, source: "user" } }) });
  render(<SettingsPage theme="light" inspectorOpen save={async () => undefined} projectId="ws" />);
  openSection("Memory");

  expect(await screen.findByRole("tab", { name: /^Facts/ })).toBeTruthy();
  expect(screen.getByRole("switch", { name: "Memory" }).getAttribute("aria-checked")).toBe("false");
  fireEvent.click(screen.getByRole("button", { name: "How memory works" }));
  expect(screen.getByRole("dialog", { name: "How memory works" }).textContent).toContain("From a week before it is due");
  expect(screen.getByText(/Memory is off/)).toBeTruthy();
  expect(screen.queryByRole("tab", { name: "Options" })).toBeNull();
});

it("offers no model for finding memories by meaning at first, and says who gets the memories before a model is chosen", async () => {
  const view = baseView();
  const models = {
    config: {}, models: [], templates: [],
    providers: [{ id: "sf", name: "SiliconFlow", status: "ready", models: [] }], embedding_models: ["sf/BAAI/bge-m3"],
  } as unknown as RuntimeSettingsView["models"];
  const calls = stubApi({ settings: { ...view, models } });
  render(<SettingsPage theme="light" inspectorOpen save={async () => undefined} projectId="ws" />);
  openSection("Memory");
  fireEvent.click(await screen.findByRole("tab", { name: "Options" }));

  const picker = await screen.findByRole("button", { name: "Memory embedding model" });
  expect(picker.textContent).toBe("Not used");
  expect(screen.getByText(/sensitive facts never are/)).toBeTruthy();
  fireEvent.click(picker);
  fireEvent.click(await screen.findByRole("menuitemradio", { name: /BAAI\/bge-m3/ }));
  await waitFor(() => expect(calls.some((call) => (
    JSON.stringify(call.body ?? {}).includes('"sf/BAAI/bge-m3"')
  ))).toBe(true));
});

it("jumps from the Skills switches to the skill files page", async () => {
  stubApi();
  const openSkills = vi.fn();
  render(<SettingsPage theme="light" inspectorOpen save={async () => undefined} projectId="ws" onOpenSkills={openSkills} />);
  openSection("Tools");

  fireEvent.click(await screen.findByRole("button", { name: "View and edit skills" }));
  expect(openSkills).toHaveBeenCalledTimes(1);
});

it("groups compaction into Context & cost, aligns stacked row menus in row-top, and moves refresh to Advanced", async () => {
  stubApi();
  const { container } = render(<SettingsPage theme="light" inspectorOpen save={async () => undefined} projectId="ws" />);

  openSection("Context & cost");
  expect(await screen.findByRole("switch", { name: "Automatically compact context" })).toBeTruthy();
  const limit = screen.getByLabelText("Context limit") as HTMLInputElement;
  expect(limit.placeholder).toBe("Model default");
  expect(limit.closest(".inp-g")?.textContent).toContain("tokens");
  expect(screen.queryByLabelText("Model list refresh")).toBeNull();

  const stacked = container.querySelector('[data-setting="llm.context_limits"]');
  expect(stacked?.querySelector('.row-top button[aria-label="More for Per-model context limits"]')).toBeTruthy();

  openSection("Advanced");
  const refresh = await screen.findByLabelText("Model list refresh");
  expect(refresh.closest(".inp-g")?.textContent).toContain("hours");
  expect(screen.getByRole("heading", { name: "Files for this project" })).toBeTruthy();
  expect(screen.getByRole("button", { name: /^Copy path for API keys/ })).toBeTruthy();

  expect(screen.getByRole("heading", { name: "Environment only" })).toBeTruthy();
  expect(container.querySelectorAll(".settings-env-row").length).toBeGreaterThan(0);
});

it("shows each environment-only variable as a row with its value", async () => {
  stubApi({ settings: baseView({}, true) });
  const { container } = render(<SettingsPage theme="light" inspectorOpen save={async () => undefined} projectId="ws" />);
  openSection("Advanced");
  await screen.findByRole("heading", { name: "Environment only" });
  const rows = [...container.querySelectorAll(".settings-env-row")];
  expect(rows.some((row) => row.querySelector(".row-ctl .path-chip"))).toBe(true);
});

it("scopes Export, Import (auto-detecting file categories), and Reset independently on About", async () => {
  const calls = stubApi();
  const createUrl = vi.fn(() => "blob:test");
  const revokeUrl = vi.fn();
  vi.stubGlobal("URL", { ...URL, createObjectURL: createUrl, revokeObjectURL: revokeUrl });
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
  const { container } = render(<SettingsPage theme="light" inspectorOpen save={async () => undefined} projectId="ws" />);
  openSection("About");

  expect(screen.getByRole("link", { name: "GitHub" })).toBeTruthy();
  expect(container.querySelectorAll('.configuration-bundle input[type="checkbox"]')).toHaveLength(0);

  fireEvent.click(screen.getByRole("button", { name: "Export…" }));
  const exportBoxes = container.querySelectorAll<HTMLInputElement>('.bundle-drawer input[type="checkbox"]');
  expect(exportBoxes).toHaveLength(6);
  expect([...exportBoxes].every((box) => box.checked)).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Download JSON" }));
  await waitFor(() => expect(calls.some((call) => call.url.includes("/settings/configuration"))).toBe(true));

  const fileInput = container.querySelector<HTMLInputElement>('.configuration-bundle input[type="file"]')!;
  const backup = new File(
    [JSON.stringify({ version: 1, categories: { settings: {}, mcp: {} } })],
    "my-backup.json",
    { type: "application/json" },
  );
  Object.defineProperty(backup, "text", { value: async () => JSON.stringify({ version: 1, categories: { settings: {}, mcp: {} } }) });
  fireEvent.change(fileInput, { target: { files: [backup] } });
  expect(await screen.findByText("my-backup.json")).toBeTruthy();
  const importBoxes = container.querySelectorAll<HTMLInputElement>('.bundle-drawer input[type="checkbox"]');
  expect(importBoxes).toHaveLength(2);
  expect([...importBoxes].every((box) => box.checked)).toBe(true);

  fireEvent.click(screen.getByRole("button", { name: "Restore defaults…" }));
  const resetBoxes = container.querySelectorAll<HTMLInputElement>('.bundle-drawer.danger input[type="checkbox"]');
  expect(resetBoxes).toHaveLength(6);
  expect([...resetBoxes].every((box) => !box.checked)).toBe(true);
  expect((screen.getByRole("button", { name: "Preview & reset" }) as HTMLButtonElement).disabled).toBe(true);
});

it("shortens file paths to ~ for the home folder and ./ inside the project", () => {
  expect(shortPath("/Users/a/.wright/settings.json", "/Users/a", "/Users/a/p")).toBe("~/.wright/settings.json");
  expect(shortPath("/Users/a/p/.wright/mcp.json", "/Users/a", "/Users/a/p")).toBe("./.wright/mcp.json");
  expect(shortPath("/Users/ab/x.json", "/Users/a", null)).toBe("/Users/ab/x.json");
});

it("views a settings file read-only, opens it in the editor, and copies its path from icons", async () => {
  const calls = stubApi();
  render(<SettingsPage theme="light" inspectorOpen save={async () => undefined} projectId="ws" />);
  openSection("Advanced");

  fireEvent.click(await screen.findByRole("button", { name: "View API keys" }));
  expect(await screen.findByText("OPENAI_API_KEY=••••••••1234")).toBeTruthy();
  expect(screen.getByText(/API key values are hidden/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Open API keys in your editor" }));
  await waitFor(() => expect(calls.some((call) => call.method === "POST"
    && call.url === "/api/v1/workspaces/ws/settings/files/keys/open")).toBe(true));
  expect(screen.getByRole("button", { name: "Copy path for API keys" })).toBeTruthy();
});

it("lists the built-in read-only allows as locked rules and turns them off from a switch", async () => {
  const calls = stubApi({ permissions: {
    read_only_commands: true,
    rules: [{ id: "builtin-read-only-rg", effect: "allow", scope: "user", text: "shell(rg *)",
      description: "Sandbox only. Still asks for: --pre", locked: true, read_only_command: true }],
  } });
  render(<SettingsPage theme="light" inspectorOpen save={async () => undefined} projectId="ws" />);
  openSection("Permissions");

  const row = (await screen.findByText("shell(rg *)")).closest("li")!;
  expect(within(row).getByText("Sandbox only")).toBeTruthy();
  expect(within(row).getByRole("img", { name: /locked|Locked|built-in/i })).toBeTruthy();
  expect(within(row).queryByRole("button")).toBeNull();

  fireEvent.click(screen.getByRole("switch", { name: "Allow read-only commands in the sandbox" }));
  await waitFor(() => expect(calls).toContainEqual(expect.objectContaining({
    method: "PUT", body: { enabled: false },
    url: expect.stringContaining("/permissions/read-only-commands"),
  })));
});

it("marks a rule that names no tool and says what it probably meant", async () => {
  const rule = { effect: "deny" as const, scope: "user" as const, description: "", locked: false };
  stubApi({ permissions: { rules: [
    { ...rule, id: "a", text: "Read(.env)", no_effect: true, suggestion: "read(.env)" },
    { ...rule, id: "b", text: "deploy(x)", no_effect: true, suggestion: "" },
    { ...rule, id: "c", text: "read(.key)", no_effect: false, suggestion: "" },
  ] } });
  render(<SettingsPage theme="light" inspectorOpen save={async () => undefined} projectId="ws" />);
  openSection("Permissions");
  fireEvent.click(await screen.findByRole("radio", { name: "Deny" }));

  const row = (text: string) => within(screen.getByText(text).closest("li")!);
  expect(row("Read(.env)").getByText(/Did you mean read\(\.env\)\?/)).toBeTruthy();
  expect(row("deploy(x)").getByText("No tool has this name, so the rule never applies.")).toBeTruthy();
  expect(row("Read(.env)").getByText("No effect")).toBeTruthy();
  expect(row("read(.key)").queryByText("No effect")).toBeNull();
});

it("offers auto review as a default and edits what its reviewer trusts", async () => {
  const settings = baseView();
  settings.settings.push(setting("auto_mode.environment", { kind: "list", default: [], value: ["github.com/acme"], user_value: ["github.com/acme"], source: "user" }));
  stubApi({ settings, permissions: { modes: ["default", "acceptEdits", "auto", "plan", "bypass"] } });
  render(<SettingsPage theme="light" inspectorOpen save={async () => undefined} projectId="ws" />);
  openSection("Permissions");
  expect(await screen.findByText("Trusted places")).toBeTruthy();
  expect(screen.getByDisplayValue("github.com/acme")).toBeTruthy();
  expect(screen.getAllByText("Auto review").length).toBeGreaterThan(1);
});

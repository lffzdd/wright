import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type {
  McpConfigView, ModelOverview, PermissionDefaultsView, ProviderStatus, RuntimeSetting, RuntimeSettingsView,
  SecretsView, SkillSwitchesView,
} from "../../../types";
import { api } from "../../../api";
import { SettingsPage } from "../SettingsPage";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function setting(key: string, patch: Partial<RuntimeSetting> = {}): RuntimeSetting {
  return {
    key, kind: "str", choices: [], minimum: null, description: "", default: "", value: "",
    source: "default", user_value: null, project_value: null, env: [], env_override: false,
    scopes: ["user"], ...patch,
  };
}

function provider(patch: Partial<ProviderStatus> & Pick<ProviderStatus, "id" | "name">): ProviderStatus {
  return {
    base_url: "https://api.example/v1", key_env: `${patch.id.toUpperCase()}_API_KEY`, protocol: "auto", builtin: true,
    enabled: true, sign_in: "", needs_base_url: false, status: "needs_key", credential: null, key_set: false,
    protocol_in_use: "chat", listed: null, ...patch,
  };
}

const overview: ModelOverview = {
  role_choices: ["claude-opus-5-5"],
  config: { path: "/home/me/.wright/providers.json", error: null },
  providers: [
    provider({ id: "openai", name: "OpenAI", base_url: "https://api.openai.com/v1", sign_in: "chatgpt" }),
    provider({
      id: "anthropic", name: "Anthropic", base_url: "https://api.anthropic.com/v1/", status: "ready",
      credential: "api_key", key_set: true, listed: { count: 12, fetched_at: Date.now() / 1000, error: null },
    }),
    provider({ id: "qwen", name: "Alibaba Qwen", base_url: null, key_env: "DASHSCOPE_API_KEY", needs_base_url: true, status: "needs_base_url" }),
  ],
  models: [
    {
      ref: "gpt-4o", name: "gpt-4o", provider: "openai", context_window: 128000, preset: false,
      price: { input: 2.5, output: 10, cache_read: null }, capabilities: ["vision", "tools"], source: "catalog",
    },
    {
      ref: "claude-opus-5-5", name: "claude-opus-5-5", provider: "anthropic", context_window: 1000000, preset: true,
      price: { input: 5, output: 25, cache_read: 0.5 }, capabilities: ["vision", "tools", "reasoning"], source: "catalog",
    },
  ],
  templates: [
    { id: "openrouter", name: "OpenRouter", base_url: "https://openrouter.ai/api/v1", key_env: "OPENROUTER_API_KEY", protocol: "auto" },
  ],
};

function view(
  patch: Record<string, Partial<RuntimeSetting>> = {}, models: ModelOverview | null = overview,
): RuntimeSettingsView {
  const base = [
    setting("llm.model", { scopes: ["user", "project"], env: ["OPENAI_MODEL"] }),
    setting("llm.memory_model", { scopes: ["user", "project"] }),
    setting("llm.models", { kind: "list", default: [], value: [] }),
    setting("llm.context_limit", { kind: "int", default: 0, value: 0, scopes: ["user", "project"] }),
    setting("llm.prices", { kind: "list", default: [], value: [] }),
    setting("session.auto_title", { kind: "bool", default: true, value: true }),
    setting("memory.enabled", { kind: "bool", default: true, value: true }),
    setting("memory.recall", { kind: "bool", default: true, value: true }),
    setting("memory.auto_extract", { kind: "bool", default: true, value: true }),
    setting("knowledge.enabled", { kind: "bool", default: false, value: false }),
    setting("knowledge.paths", { kind: "list", default: ["docs", "README.md"], value: ["docs", "README.md"] }),
    setting("sandbox.default_execution", { kind: "choice", choices: ["sandbox", "host"], default: "sandbox", value: "sandbox" }),
    setting("tools.web_search", { kind: "choice", choices: ["auto", "tavily", "brave", "off"], default: "auto", value: "auto" }),
  ];
  return {
    app: { version: "0.1.0", platform: "macOS (arm64)" },
    paths: { user: "/home/me/.wright/settings.json", project: "/repo/.wright/settings.json" },
    settings: base.map((item) => ({ ...item, ...patch[item.key] })),
    warnings: [],
    models: models ?? undefined,
    environment: [{ name: "WRIGHT_HOME", value: null, description: "" }],
  };
}

const secrets = (patch: Record<string, SecretsView["secrets"][number]["source"]> = {}): SecretsView => ({
  path: "/home/me/.wright/.env",
  secrets: ["OPENAI_API_KEY", "ANTHROPIC_API_KEY", "TAVILY_API_KEY", "BRAVE_API_KEY", "SILICONFLOW_API_KEY"].map((name) => ({
    name, group: "models", source: patch[name] ?? (name === "ANTHROPIC_API_KEY" ? "file" : "missing"),
  })),
});

const permissions = (mode = "default"): PermissionDefaultsView => ({
  mode, modes: ["default", "acceptEdits", "bypass", "plan"], path: "/home/me/.wright/permission_settings.json", project: true,
  rules: [
    { id: "b1", effect: "deny", scope: "user", text: "shell(rm -* /)", description: "", locked: true },
    { id: "a1", effect: "ask", scope: "project", text: "shell(git push*)", description: "", locked: false },
  ],
});

const skills = (enabled = true): SkillSwitchesView => ({
  skills: [{ id: "lint", name: "lint", description: "Run lint", enabled }], errors: [], locked: false,
});

const mcp = (servers: McpConfigView["servers"] = []): McpConfigView => ({
  project_trusted: false, files: { user: { path: "/home/me/.wright/mcp.json", error: null } }, servers,
});

type Call = { url: string; method: string; body: unknown };

/**
 * A fake server: each resource answers GET with its first response and each
 * write with the next one. ``settings`` lists runtime settings views.
 */
function stubServer(responses: {
  /** Tokens without prices, as with a ChatGPT plan. */
  unpricedUsage?: boolean;
  settings?: RuntimeSettingsView[];
  secrets?: SecretsView[];
  permissions?: PermissionDefaultsView[];
  skills?: SkillSwitchesView[];
  mcp?: McpConfigView[];
  mcpCheck?: Array<{ status: string; tool_count: number; log: string[]; error?: string | null }>;
  refreshError?: string;
} = {}) {
  const calls: Call[] = [];
  const counters: Record<string, number> = {};
  let chatgpt = { connected: false, sharing: false, email: "", usage_url: "https://chatgpt.com/#settings/Usage" };
  const pick = <T,>(name: string, list: T[] | undefined, fallback: T, write: boolean): T => {
    const items = list ?? [fallback];
    counters[name] = (counters[name] ?? 0) + (write ? 1 : 0);
    return items[Math.min(counters[name], items.length - 1)];
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const write = method !== "GET";
    calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    let body: unknown;
    if (url.includes("/settings/secrets")) body = pick("secrets", responses.secrets, secrets(), write);
    else if (url.includes("/settings/permissions")) body = pick("permissions", responses.permissions, permissions(), write);
    else if (url.includes("/settings/skills")) body = pick("skills", responses.skills, skills(), write);
    else if (url.includes("/settings/mcp/") && url.includes("/check")) {
      const checks = responses.mcpCheck ?? [{ status: "connected", tool_count: 3, log: ["connected", "tools_listed"] }];
      const idx = counters.mcpCheck ?? 0;
      counters.mcpCheck = idx + 1;
      body = checks[Math.min(idx, checks.length - 1)];
    } else if (url.includes("/settings/mcp")) body = pick("mcp", responses.mcp, mcp(), write);
    else if (url.includes("/settings/plugins")) body = { plugins: [] };
    else if (url.includes("/settings/hooks/project")) body = { status: "none", files: [], hooks: [], problems: [] };
    else if (url.includes("/settings/hooks")) body = { path: "", error: null, hooks: [] };
    else if (url.includes("/settings/usage")) {
      const recentDays = Array.from({ length: 14 }, (_, idx) => {
        const day = `2026-11-${String(idx + 11).padStart(2, "0")}`;
        if (day === "2026-11-22") return { day, cost_usd: 1.5, tokens: 12000, requests: 4 };
        if (day === "2026-11-23") return { day, cost_usd: 3.5, tokens: 24000, requests: 8 };
        if (day === "2026-11-24") return { day, cost_usd: 4.0, tokens: 30000, requests: 10 };
        return { day, cost_usd: 0, tokens: 0, requests: 0 };
      }).map((day) => responses.unpricedUsage ? { ...day, cost_usd: 0 } : day);
      body = {
        month: "2026-11",
        days: [
          {
            day: "2026-11-22", cost_usd: 1.5, tokens: 12000, input_tokens: 9000, output_tokens: 3000,
            requests: 4, unknown: 0, reserved_usd: 0, pending: 0,
          },
          {
            day: "2026-11-23", cost_usd: 3.5, tokens: 24000, input_tokens: 18000, output_tokens: 6000,
            requests: 8, unknown: 0, reserved_usd: 0, pending: 0,
          },
          {
            day: "2026-11-24", cost_usd: 4.0, tokens: 30000, input_tokens: 23000, output_tokens: 7000,
            requests: 10, unknown: 0, reserved_usd: 0, pending: 0,
          },
        ],
        recent_days: recentDays,
        totals: {
          cost_usd: 9.0, tokens: 66000, input_tokens: 50000, output_tokens: 16000, requests: 22,
          sessions: 6, avg_session_minutes: 14.4, unknown: 0, reserved_usd: 0, pending: 0,
        },
        comparison: {
          previous_month: "2026-10", previous_cost_usd: 8.0, has_previous_data: true, delta_pct: 12.5,
        },
        forecast: {
          elapsed_days: 24, total_days: 30, projected_cost_usd: 11.25,
        },
      };
    }
    else if (url.includes("/settings/chatgpt/login")) {
      chatgpt = { connected: true, sharing: true, email: "ada@example.com", usage_url: chatgpt.usage_url };
      body = { ok: true, ...chatgpt };
    } else if (url.includes("/settings/chatgpt")) {
      chatgpt = { connected: false, sharing: false, email: "", usage_url: chatgpt.usage_url };
      body = chatgpt;
    } else if (url.includes("/models")) {
      body = { count: 3, fetched_at: Date.now() / 1000, error: responses.refreshError ?? null };
    } else if (url.includes("/settings/providers")) {
      body = method === "DELETE" ? { ok: true } : overview.providers[0];
    } else {
      body = { ...pick("settings", responses.settings, view(), write), chatgpt };
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
  return calls;
}

const writes = (calls: Call[]) => calls.filter((call) => call.method !== "GET").map(({ url, method, body }) => ({ url, method, body }));
const settingWrites = (calls: Call[]) => writes(calls).filter((call) => /\/settings$/.test(call.url)).map((call) => call.body);
const page = (projectId: string | null = null) => render(<SettingsPage theme="light" inspectorOpen save={async () => undefined} projectId={projectId} />);
const openSection = (name: string, tab = "") => {
  fireEvent.click(within(screen.getByRole("navigation")).getByRole("tab", { name }));
  if (tab) fireEvent.click(within(screen.getByRole("tablist", { name })).getByRole("tab", { name: tab }));
};

describe("SettingsPage rows", () => {
  it("saves how thinking is shown from the appearance card", async () => {
    stubServer();
    const save = vi.fn(async () => undefined);
    render(<SettingsPage theme="light" thoughtStyle="quiet" inspectorOpen save={save} projectId={null} />);
    openSection("Appearance");
    expect((await screen.findByRole("radio", { name: "Quiet" })).getAttribute("aria-checked")).toBe("true");
    fireEvent.click(screen.getByRole("radio", { name: "Prominent" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ thought_style: "lead" }));
  });

  it("saves whether finished turns fold their work from the appearance card", async () => {
    stubServer();
    const save = vi.fn(async () => undefined);
    render(<SettingsPage theme="light" turnSteps="fold" inspectorOpen save={save} projectId={null} />);
    openSection("Appearance");
    expect((await screen.findByRole("radio", { name: "Fold when done" })).getAttribute("aria-checked")).toBe("true");
    fireEvent.click(screen.getByRole("radio", { name: "Always show" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ turn_steps: "expand" }));
  });

  it("locks keys the environment sets and lists them at the top of their section", async () => {
    const locked = { value: "env-model", source: "env" as const, env_override: true, env_set: "OPENAI_MODEL" };
    stubServer({ settings: [view({ "llm.model": locked })] });
    page("ws");
    openSection("Models");
    expect(await screen.findByText("Locked by environment variables: 1")).toBeTruthy();
    openSection("Appearance");
    expect(screen.queryByText(/Locked by environment/)).toBeNull();
    openSection("Models");
    expect(screen.getByText(/Set by OPENAI_MODEL in the environment\. Unset it/)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Main model" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("writes the user file by default and the project file when asked", async () => {
    const selected = "claude-opus-5-5";
    const project = view({ "llm.model": { value: selected, source: "project", project_value: selected } });
    const calls = stubServer({ settings: [view(), project] });
    page("ws");
    openSection("Models");
    const model = await screen.findByRole("button", { name: "Main model" });
    expect(calls.find((call) => call.url.endsWith("/settings"))?.url).toBe("/api/v1/workspaces/ws/settings");

    fireEvent.click(model);
    fireEvent.click(screen.getByRole("menuitem", { name: /Set for this project only/ }));
    expect(screen.getByText("This project")).toBeTruthy();
    fireEvent.click(model);
    fireEvent.click(screen.getByRole("menuitemradio", { name: /claude-opus-5-5/ }));
    await vi.waitFor(() => expect(settingWrites(calls)).toHaveLength(1));
    expect(settingWrites(calls)).toEqual([{ scope: "project", key: "llm.model", value: selected }]);
  });

  it("writes booleans and choices, and resets a key to null", async () => {
    const limit = { user_value: 64000, value: 64000, source: "user" as const };
    const calls = stubServer({ settings: [view({ "llm.context_limit": limit })] });
    page();
    openSection("Tools");
    await screen.findByRole("button", { name: "Search provider" });
    expect(calls.find((call) => call.url.endsWith("/settings"))?.url).toBe("/api/v1/settings");
    // Without a project nothing can be set for one.
    expect(screen.queryByRole("menuitem", { name: /this project only/ })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Search provider" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Brave" }));
    openSection("Models", "Context & cost");
    fireEvent.click(await screen.findByRole("button", { name: "More for Context length" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Reset" }));
    openSection("General");
    fireEvent.click(screen.getByRole("switch", { name: "Name sessions automatically" }));
    await vi.waitFor(() => expect(settingWrites(calls)).toHaveLength(3));
    expect(settingWrites(calls)).toEqual([
      { scope: "user", key: "tools.web_search", value: "brave" },
      { scope: "user", key: "llm.context_limit", value: null },
      { scope: "user", key: "session.auto_title", value: false },
    ]);
  });

  it("closes on Escape after the focused control is gone", async () => {
    stubServer({});
    const onClose = vi.fn();
    render(<SettingsPage theme="light" inspectorOpen save={async () => undefined} onClose={onClose} />);
    (document.activeElement as HTMLElement | null)?.blur();
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("shows a server refusal", async () => {
    stubServer();
    page();
    openSection("Models", "Context & cost");
    const limit = await screen.findByRole("button", { name: "Context length" });
    const refusal = {
      message: "llm.context_limit must be at least 0",
      code: "error.setting_minimum", params: { key: "llm.context_limit", minimum: "0" },
    };
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: refusal }), { status: 400 })));
    fireEvent.click(limit);
    fireEvent.click(screen.getByRole("menuitemradio", { name: "200K tokens" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Context length must be at least 0.");
  });

  it("matches trigger width and aligns settings dropdowns to the right edge", async () => {
    const rect = (left: number, top: number, width: number, height: number) => ({
      left, right: left + width, top, bottom: top + height, width, height, x: left, y: top, toJSON: () => ({}),
    });
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      return this.getAttribute("role") === "menu" ? rect(0, 0, 260, 140) : rect(500, 120, 220, 32);
    });
    stubServer();
    page();
    fireEvent.click(screen.getByRole("button", { name: "Interface language" }));
    const languageMenu = screen.getByRole("menu", { name: "Interface language" });
    expect(languageMenu.style.minWidth).toBe("220px");
    expect(languageMenu.style.left).toBe("460px");
    fireEvent.keyDown(languageMenu, { key: "Escape" });

    openSection("Tools");
    fireEvent.click(await screen.findByRole("button", { name: "Search provider" }));
    const searchMenu = screen.getByRole("menu", { name: "Search provider" });
    expect(searchMenu.style.minWidth).toBe("220px");
    expect(searchMenu.style.left).toBe("460px");
  });

  it("keeps user-only rows menu-free, resets on default choice, and places project menus left", async () => {
    const custom = view({
      "tools.web_search": { user_value: "brave", value: "brave", source: "user" },
      "llm.context_limit": { user_value: 64000, value: 64000, source: "user" },
    });
    const calls = stubServer({ settings: [custom] });
    page("ws");
    openSection("Tools");
    const search = await screen.findByRole("button", { name: "Search provider" });
    expect(search.textContent).toBe("Brave");
    expect(screen.queryByRole("button", { name: "More for Search provider" })).toBeNull();

    fireEvent.click(search);
    const items = within(screen.getByRole("menu", { name: "Search provider" })).getAllByRole("menuitemradio");
    expect(items.map((item) => item.textContent)).toEqual(["Automatic", "Tavily", "Brave", "Off"]);
    fireEvent.click(items[0]);
    await vi.waitFor(() => expect(settingWrites(calls)).toEqual([
      { scope: "user", key: "tools.web_search", value: null },
    ]));

    openSection("Models", "Context & cost");
    const more = await screen.findByRole("button", { name: "More for Context length" });
    const limit = screen.getByRole("button", { name: "Context length" });
    expect(Boolean(more.compareDocumentPosition(limit) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true);
  });

  it("shows saving progress in the header without inserting a body-shifting banner", async () => {
    let finishSave: (() => void) | undefined;
    const save = vi.fn(() => new Promise<void>((resolve) => { finishSave = resolve; }));
    stubServer();
    const { container } = render(<SettingsPage theme="light" inspectorOpen save={save} projectId={null} />);
    openSection("Appearance");
    fireEvent.click(await screen.findByRole("radio", { name: "Dark" }));

    const main = container.querySelector(".set-main") as HTMLElement;
    expect(main.querySelector(".runtime-notice")).toBeNull();
    expect(main.querySelector(":scope > p")).toBeNull();

    await waitFor(() => expect(container.querySelector(".set-head .set-saved")?.textContent).toBe("Saving…"));
    expect(main.querySelector(".runtime-notice")).toBeNull();
    expect(main.querySelector(":scope > p")).toBeNull();

    finishSave?.();
    await waitFor(() => expect(container.querySelector(".set-head .set-saved")?.textContent).toBe("Saved."));
    expect(main.querySelector(".runtime-notice")).toBeNull();
  });
});

describe("SettingsPage models", () => {
  /** Opens a provider's summary row, as a person does, to reach its details. */
  const openRow = (name: string) => {
    const row = screen.getByText(name).closest("li") as HTMLElement;
    fireEvent.click(row.querySelector(".prov-head") as HTMLElement);
    return row;
  };

  /** The Models section at its list of providers. */
  const openProviders = async () => {
    openSection("Models");
    fireEvent.click(await screen.findByRole("tab", { name: "Providers" }));
  };

  it("shows a refused key with where it comes from, and lists every provider in one list", async () => {
    const refused = provider({
      id: "openai", name: "OpenAI", base_url: "https://api.openai.com/v1", sign_in: "chatgpt", status: "key_refused",
      credential: "api_key", key_set: true,
      listed: { count: 0, fetched_at: Date.now() / 1000, error: "OpenAI refused the key (HTTP 401)" },
    });
    const models = { ...overview, providers: [refused, ...overview.providers.slice(1)] };
    stubServer({ settings: [view({}, models)], secrets: [secrets({ OPENAI_API_KEY: "env" })] });
    page();
    openSection("Models");
    const notice = await screen.findByRole("alert");
    expect(within(notice).getByText("OpenAI refused OPENAI_API_KEY")).toBeTruthy();
    expect(within(notice).getByText(/unset OPENAI_API_KEY in your shell/)).toBeTruthy();
    expect(screen.getByText("Key refused")).toBeTruthy();
    expect(screen.getByText("From the environment")).toBeTruthy();
    expect(screen.getByText("Anthropic")).toBeTruthy();
    expect(screen.getByText("Alibaba Qwen")).toBeTruthy();
  });

  it.each([["needs_key", "Providers"], ["ready", "Models"]] as const)("opens with providers %s at %s", async (state, tab) => {
    const models = { ...overview, providers: overview.providers.map((item) => ({ ...item, status: state })) };
    stubServer({ settings: [view({}, models)] });
    page();
    openSection("Models");
    const parts = within(await screen.findByRole("tablist", { name: "Models" }));
    expect(parts.getByRole("tab", { name: tab }).getAttribute("aria-selected")).toBe("true");
    expect(Boolean(screen.queryByRole("button", { name: /Add provider/ }))).toBe(tab === "Providers");
    expect(Boolean(screen.queryByText("Main model"))).toBe(tab === "Models");
  });

  it("puts every use of a model on one tab, and leads from each to the providers", async () => {
    const extra = ["images.model", "voice.model", "knowledge.embedding_model", "knowledge.rerank_model", "memory.embedding_model"];
    const shown = view({}, overview);
    stubServer({ settings: [{ ...shown, settings: [...shown.settings, ...extra.map((key) => setting(key))] }] });
    page();
    openSection("Models");
    await screen.findByRole("button", { name: "Main model" });
    for (const name of ["Image model", "Speech model", "Knowledge rerank model", "Memory embedding model"]) {
      expect(screen.getByRole("button", { name })).toBeTruthy();
    }
    fireEvent.click(screen.getByRole("button", { name: "Knowledge embedding model" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Manage providers and models" }));
    expect(await screen.findByRole("button", { name: /Add provider/ })).toBeTruthy();
  });

  it("lists a provider's models of every kind, and sets what each is used for", async () => {
    const models: ModelOverview = { ...overview, embedding_models: ["anthropic/embed-1", "openai/other"], image_models: ["anthropic/draw-1"] };
    const shown = view({}, models);
    const roles = [setting("knowledge.embedding_model", { value: "anthropic/embed-1" }), setting("memory.embedding_model"), setting("images.model")];
    const calls = stubServer({ settings: [{ ...shown, settings: [...shown.settings, ...roles] }] });
    page();
    await openProviders();
    await screen.findByText("Anthropic");
    const card = within(openRow("Anthropic"));
    expect(card.getAllByRole("radio").map((chip) => chip.textContent)).toEqual(["All", "Chat", "Image", "Embedding"]);
    fireEvent.click(card.getByRole("radio", { name: "Embedding" }));
    expect(card.queryByText("draw-1")).toBeNull();
    expect(card.queryByRole("button", { name: "Disable all" })).toBeNull();
    expect(card.getByText("Knowledge embedding model")).toBeTruthy();
    fireEvent.click(card.getByRole("button", { name: "Use embed-1 for…" }));
    expect(screen.getByRole("menuitemradio", { name: "Knowledge embedding model" }).getAttribute("aria-checked")).toBe("true");
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Memory embedding model" }));
    await vi.waitFor(() => expect(settingWrites(calls)).toEqual([
      { scope: "user", key: "memory.embedding_model", value: "anthropic/embed-1" },
    ]));
  });

  it("shows provider readiness and saves a key, then fetches that provider's models", async () => {
    const calls = stubServer({ secrets: [secrets(), secrets({ OPENAI_API_KEY: "file" })] });
    page();
    await openProviders();
    expect(await screen.findByText("Ready")).toBeTruthy();
    expect(within(openRow("Anthropic")).getByText(/12 models listed/)).toBeTruthy();
    const openai = openRow("OpenAI");
    const field = within(openai).getByLabelText("Value for OPENAI_API_KEY") as HTMLInputElement;
    expect(field.type).toBe("password");
    fireEvent.change(field, { target: { value: "sk-test" } });
    fireEvent.click(within(openai).getByRole("button", { name: "Save and verify" }));
    await vi.waitFor(() => expect(within(openai).getByText("Saved in .env")).toBeTruthy());
    await vi.waitFor(() => expect(writes(calls).map((call) => call.url)).toEqual([
      "/api/v1/settings/secrets/OPENAI_API_KEY", "/api/v1/settings/providers/openai/models",
    ]));
    expect(writes(calls)[0].body).toEqual({ value: "sk-test" });
    expect(document.body.textContent).not.toContain("sk-test");
    // The overview reloads so the provider status follows the new key.
    expect(calls.filter((call) => call.url === "/api/v1/settings" && call.method === "GET").length).toBeGreaterThan(1);
  });

  it("signs in with ChatGPT from the OpenAI provider and fetches its models", async () => {
    const calls = stubServer();
    page();
    await openProviders();
    await screen.findByText("OpenAI");
    openRow("OpenAI");
    fireEvent.click(await screen.findByRole("button", { name: "Continue with ChatGPT" }));
    expect(await screen.findByText("Signed in as ada@example.com")).toBeTruthy();
    await vi.waitFor(() => expect(writes(calls).map((call) => call.url)).toContain("/api/v1/settings/providers/openai/models"));
    expect(screen.queryByText(/access_token|sk-/)).toBeNull();
  });

  it("adds a provider from a template", async () => {
    const calls = stubServer();
    page();
    await openProviders();
    fireEvent.click(await screen.findByRole("button", { name: "Add provider" }));
    fireEvent.click(screen.getByRole("button", { name: "Provider" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: /OpenRouter/ }));
    expect(screen.getByText(/Requests go to https:\/\/openrouter.ai\/api\/v1 with the key in OPENROUTER_API_KEY/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Add and connect" }));
    await vi.waitFor(() => expect(writes(calls)).toEqual([
      { url: "/api/v1/settings/providers", method: "POST", body: { template: "openrouter" } },
    ]));
    await vi.waitFor(() => expect(screen.queryByRole("button", { name: "Add and connect" })).toBeNull());
  });

  it("adds a custom endpoint and sets the endpoint Qwen needs", async () => {
    const calls = stubServer();
    page();
    await openProviders();
    await screen.findByText("Alibaba Qwen");
    const endpoint = within(openRow("Alibaba Qwen")).getByLabelText("Endpoint of Alibaba Qwen");
    fireEvent.change(endpoint, { target: { value: "https://ws.aliyuncs.com/compatible-mode/v1" } });
    fireEvent.blur(endpoint);
    fireEvent.click(screen.getByRole("button", { name: "Add provider" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Gateway" } });
    fireEvent.change(screen.getByLabelText("Base URL"), { target: { value: "https://gw.example/v1" } });
    fireEvent.click(screen.getByRole("button", { name: "API" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Anthropic Messages" }));
    fireEvent.click(screen.getByRole("checkbox", { name: /enter later/ }));
    fireEvent.click(screen.getByRole("button", { name: "Add and connect" }));
    await vi.waitFor(() => expect(writes(calls)).toEqual([
      { url: "/api/v1/settings/providers/qwen", method: "PUT", body: { base_url: "https://ws.aliyuncs.com/compatible-mode/v1" } },
      {
        url: "/api/v1/settings/providers", method: "POST",
        body: { name: "Gateway", base_url: "https://gw.example/v1", protocol: "messages", needs_key: true },
      },
    ]));
  });

  it("offers only the models allowed by the switcher for role assignment", async () => {
    const models: ModelOverview = {
      ...overview,
      models: [...overview.models, { ...overview.models[1], ref: "claude-sonnet", name: "claude-sonnet" }],
    };
    const list = ["claude-opus-5-5"];
    const calls = stubServer({ settings: [view({ "llm.models": { user_value: list, value: list } }, models)] });
    page();
    openSection("Models");
    fireEvent.click(await screen.findByRole("button", { name: "Main model" }));
    const menu = screen.getByRole("menu", { name: "Main model" });
    expect(within(menu).getAllByRole("menuitemradio")).toHaveLength(1);
    const available = within(menu).getByRole("menuitemradio", { name: /claude-opus-5-5/ });
    expect(available.textContent).toContain("1M");
    fireEvent.click(available);
    await vi.waitFor(() => expect(settingWrites(calls)).toEqual([
      { scope: "user", key: "llm.model", value: "claude-opus-5-5" },
    ]));
  });

  it("scopes bulk toggles to matching models from the open provider", async () => {
    const anthropic = overview.models[1];
    const models = { ...overview, models: [
      ...overview.models,
      ...Array.from({ length: 5 }, (_, n) => ({ ...anthropic, ref: `other-${n}`, name: `other-${n}` })),
    ] };
    const calls = stubServer({ settings: [view({}, models)] });
    page();
    await openProviders();
    await screen.findByText("Anthropic");
    const card = within(openRow("Anthropic"));
    expect(card.queryByRole("switch", { name: /gpt-4o/ })).toBeNull();
    const filter = card.getByRole("searchbox", { name: "Filter models" });
    fireEvent.change(filter, { target: { value: "no-match" } });
    expect(card.getByText("No matching models")).toBeTruthy();
    const disable = card.getByRole("button", { name: "Disable all" }) as HTMLButtonElement;
    expect(disable.disabled).toBe(true);
    fireEvent.change(filter, { target: { value: "opus" } });
    fireEvent.click(disable);
    await vi.waitFor(() => expect(settingWrites(calls)).toEqual([
      { scope: "user", key: "llm.disabled_models", value: ["anthropic/claude-opus-5-5"] },
    ]));
  });

  it("reports a refresh error returned with HTTP 200", async () => {
    stubServer({ refreshError: "401 from provider" });
    page();
    await openProviders();
    await screen.findByText("Anthropic");
    fireEvent.click(within(openRow("Anthropic")).getByRole("button", { name: "Check again" }));
    expect(await screen.findByText("401 from provider")).toBeTruthy();
    expect(screen.queryByText("Saved.")).toBeNull();
  });

  it("starts from automatic model choices, saves a custom list, and restores automatic choices", async () => {
    const first = "claude-opus-5-5";
    const second = "claude-sonnet";
    const models: ModelOverview = {
      ...overview,
      automatic_choices: [first],
      models: [...overview.models, {
        ref: second, name: second, provider: "anthropic", context_window: null, preset: false,
        price: null, source: "listed",
      }],
    };
    const values = [first, second];
    const custom = view({ "llm.models": { user_value: values, value: values, source: "user" } }, models);
    const calls = stubServer({ settings: [view({}, models), custom, view({}, models)] });
    page();
    openSection("Models");
    expect(await screen.findByText("Automatic · 1 model")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Models to switch to" }));
    expect(screen.getByRole("button", { name: `Remove ${first}` })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: second }));
    expect(settingWrites(calls)).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Custom · 2 models")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Models to switch to" }));
    fireEvent.click(screen.getByRole("button", { name: "Auto" }));
    expect(settingWrites(calls)).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await vi.waitFor(() => expect(settingWrites(calls)).toEqual([
      { scope: "user", key: "llm.models", value: values },
      { scope: "user", key: "llm.models", value: null },
    ]));
  });

  it("still works with a server that sends no provider overview", async () => {
    stubServer({ settings: [view({}, null)] });
    page();
    openSection("Models");
    expect(await screen.findByRole("button", { name: "Main model" })).toBeTruthy();
    expect(screen.queryByText("Ready")).toBeNull();
  });

  it("warns when the chosen model would stop new sessions", async () => {
    stubServer({ settings: [view(
      { "llm.memory_model": { value: "gpt-4o", user_value: "gpt-4o", source: "user" } },
      { ...overview, problems: { "llm.memory_model": "Set OPENAI_API_KEY in .env to use OpenAI (gpt-4o)" } },
    )] });
    page();
    openSection("Models");
    expect(await screen.findByText("New sessions will not start: Set OPENAI_API_KEY in .env to use OpenAI (gpt-4o)")).toBeTruthy();
  });
});

describe("SettingsPage prices", () => {
  it("saves valid rows and holds back an invalid one", async () => {
    const calls = stubServer({ settings: [view({ "llm.prices": { user_value: ["kimi-k3=3/15"], value: ["kimi-k3=3/15"], source: "user" } })] });
    page();
    openSection("Models", "Context & cost");
    await screen.findByLabelText("Input $/M 1");
    expect((screen.getByLabelText("Model 1") as HTMLInputElement).value).toBe("kimi-k3");

    fireEvent.click(screen.getByRole("button", { name: "Add a price" }));
    fireEvent.change(screen.getByLabelText("Model 2"), { target: { value: "mine" } });
    fireEvent.change(screen.getByLabelText("Input $/M 2"), { target: { value: "abc" } });
    fireEvent.keyDown(screen.getByLabelText("Input $/M 2"), { key: "Enter" });
    expect((await screen.findByRole("alert")).textContent).toMatch(/must be numbers/);
    expect(settingWrites(calls)).toHaveLength(0);

    fireEvent.change(screen.getByLabelText("Input $/M 2"), { target: { value: "0.5" } });
    fireEvent.change(screen.getByLabelText("Output $/M 2"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("Cache read $/M 2"), { target: { value: "0.1" } });
    fireEvent.keyDown(screen.getByLabelText("Cache read $/M 2"), { key: "Enter" });
    await vi.waitFor(() => expect(settingWrites(calls)).toEqual([
      { scope: "user", key: "llm.prices", value: ["kimi-k3=3/15", "mine=0.5/2/0.1"] },
    ]));
  });
});

describe("SettingsPage permissions", () => {
  it("asks before a mode that stops asking, and keeps built-in rules", async () => {
    const confirm = vi.fn(() => true);
    vi.stubGlobal("confirm", confirm);
    const calls = stubServer({ permissions: [permissions(), permissions("bypass")] });
    page("ws");
    openSection("Permissions");
    fireEvent.click(await screen.findByRole("radio", { name: /Full auto/ }));
    await vi.waitFor(() => expect(writes(calls)).toEqual([
      { url: "/api/v1/workspaces/ws/settings/permissions/mode", method: "PUT", body: { mode: "bypass" } },
    ]));
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("button", { name: "Remove shell(rm -* /)" })).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: "Ask" }));
    expect(screen.getByRole("button", { name: "Remove shell(git push*)" })).toBeTruthy();
  });

  it("adds a deny rule for this project via the collapsible form", async () => {
    const calls = stubServer();
    page("ws");
    openSection("Permissions");
    fireEvent.click(await screen.findByRole("radio", { name: "Deny" }));
    expect(screen.queryByRole("textbox", { name: "Rule" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Add rule" }));
    fireEvent.change(await screen.findByRole("textbox", { name: "Rule" }), { target: { value: "terraform destroy*" } });
    const submit = screen.getAllByRole("button", { name: "Add rule" }).at(-1) as HTMLElement;
    fireEvent.click(submit);
    await vi.waitFor(() => expect(writes(calls)).toEqual([{
      url: "/api/v1/workspaces/ws/settings/permissions/rules", method: "POST",
      body: { effect: "deny", scope: "project", text: "shell(terraform destroy*)" },
    }]));
  });

  it("asks before running commands on the host", async () => {
    const confirm = vi.fn(() => false);
    vi.stubGlobal("confirm", confirm);
    const calls = stubServer();
    page();
    openSection("Permissions");
    fireEvent.click(await screen.findByRole("radio", { name: "Host" }));
    await vi.waitFor(() => expect(confirm).toHaveBeenCalled());
    expect(settingWrites(calls)).toHaveLength(0);
  });

  it("keeps rule form collapsed by default, scrolls built-in rules, and places egress mode in Advanced", async () => {
    const base = view({
      "sandbox.default_execution": { kind: "choice", choices: ["sandbox", "host"], default: "sandbox", value: "host", source: "user" },
    });
    const withSandbox: RuntimeSettingsView = {
      ...base,
      settings: [
        ...base.settings,
        setting("sandbox.egress", { kind: "choice", choices: ["proxy", "legacy"], default: "proxy", value: "proxy" }),
        setting("sandbox.network_policy", { kind: "choice", choices: ["deny", "ask", "allow"], default: "deny", value: "ask" }),
        setting("mcp.trust_project", { kind: "bool", default: false, value: false }),
      ],
    };
    stubServer({ settings: [withSandbox] });
    const { container } = page("ws");
    openSection("Permissions");

    const rulesGroup = await screen.findByRole("radiogroup", { name: "Rules" });
    const ruleRadios = within(rulesGroup).getAllByRole("radio").map((el) => el.getAttribute("aria-label"));
    expect(ruleRadios).toEqual(["Allow", "Ask", "Deny"]);
    expect(screen.queryByRole("textbox", { name: "File or directory path" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Add rule" }));
    expect((screen.getByRole("textbox", { name: "File or directory path" }) as HTMLInputElement).placeholder)
      .toBe("For example, src/config.ts");

    fireEvent.click(within(rulesGroup).getByRole("radio", { name: "Deny" }));
    expect(container.querySelector(".permission-rule-scroll")).toBeTruthy();
    expect(screen.getByText("Built-in")).toBeTruthy();
    expect(screen.getByRole("img", { name: "Built-in rules cannot be removed" })).toBeTruthy();

    const policyGroup = screen.getByRole("radiogroup", { name: "Network access" });
    expect(within(policyGroup).getAllByRole("radio").map((el) => el.textContent)).toEqual(["Deny", "Ask", "Allow"]);
    expect(container.querySelector('[data-setting="sandbox.network_policy"]')?.className).toContain("dim");
    expect(container.querySelector('[data-setting="sandbox.egress"]')).toBeNull();

    openSection("Advanced");
    expect(await screen.findByRole("radiogroup", { name: "Sandbox network mode" })).toBeTruthy();
    expect(container.querySelector('[data-setting="sandbox.egress"]')?.className).toContain("dim");
    expect(screen.getByRole("switch", { name: "Start every project's MCP servers" })).toBeTruthy();

    openSection("Tools", "MCP");
    expect(screen.queryByRole("switch", { name: "Start every project's MCP servers" })).toBeNull();
  });
});

describe("SettingsPage tools", () => {
  it("turns a skill off and adds an MCP server without echoing its values", async () => {
    const saved = mcp([{
      name: "docs", scope: "user", transport: "stdio", command: "npx", args: ["docs"], url: "", env: ["TOKEN"], headers: [],
      problem: null, shadowed: false, active: true,
    }]);
    const calls = stubServer({ skills: [skills(), skills(false)], mcp: [mcp(), saved] });
    page();
    openSection("Tools", "Skills");
    fireEvent.click(await screen.findByRole("switch", { name: "Turn lint on or off" }));
    openSection("Tools", "MCP");
    fireEvent.click(await screen.findByRole("button", { name: "Add manually" }));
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
      { url: "/api/v1/settings/skills/lint", method: "PUT", body: { enabled: false } },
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
    page();
    openSection("Tools", "MCP");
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
    render(<SettingsPage theme="light" inspectorOpen save={async () => undefined} projectId={null}
      liveMcp={{ id: "live", servers: [{ name: "docs", status: "failed", tool_count: 0, error: "exited with code 1" }] }} />);
    openSection("Tools", "MCP");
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
    page("ws");
    openSection("Tools", "MCP");
    fireEvent.click(await screen.findByRole("button", { name: "Start" }));
    await vi.waitFor(() => expect(calls.filter((call) => call.url.endsWith("/mcp/repo/trust")).map((call) => call.body))
      .toEqual([{ approved: true }]));
  });
});

describe("SettingsPage navigation", () => {
  it("searches across sections and hides gated options until turned on", async () => {
    stubServer();
    page();
    openSection("Memory & knowledge", "Knowledge");
    expect(await screen.findByText(/Turn on the knowledge base/)).toBeTruthy();
    expect(document.querySelector('[data-setting="knowledge.paths"]')).toBeNull();

    fireEvent.change(screen.getByRole("searchbox", { name: "Search settings" }), { target: { value: "indexed paths" } });
    expect(document.querySelector('[data-setting="knowledge.paths"]')).toBeTruthy();
    expect(screen.queryByRole("combobox", { name: "Model" })).toBeNull();

    fireEvent.change(screen.getByRole("searchbox", { name: "Search settings" }), { target: { value: "theme" } });
    expect(screen.getByRole("radio", { name: "Dark" })).toBeTruthy();

    fireEvent.change(screen.getByRole("searchbox", { name: "Search settings" }), { target: { value: "TAVILY" } });
    expect(document.querySelector('[data-secret="TAVILY_API_KEY"]')).toBeTruthy();

    fireEvent.change(screen.getByRole("searchbox", { name: "Search settings" }), { target: { value: "zzz" } });
    expect(screen.getByText(/No setting matches/)).toBeTruthy();
  });

  it("shows configuration keys only when asked", async () => {
    stubServer();
    page();
    openSection("Models");
    await screen.findByRole("button", { name: "Main model" });
    expect(screen.queryByText("llm.model")).toBeNull();
    openSection("Advanced");
    fireEvent.click(screen.getByRole("switch", { name: "Show configuration keys" }));
    expect(screen.getByText("WRIGHT_HOME")).toBeTruthy();
    openSection("Models");
    expect(screen.getByText("llm.model")).toBeTruthy();
  });
});

describe("SettingsPage memory", () => {
  it("turns memory parts off and folds them away when memory is off", async () => {
    const calls = stubServer({ settings: [view(), view({ "memory.enabled": { value: false, user_value: false, source: "user" } })] });
    page();
    openSection("Memory & knowledge", "Memory");
    fireEvent.click(await screen.findByRole("tab", { name: "Options" }));
    fireEvent.click(await screen.findByRole("switch", { name: "Recall related things on its own" }));
    await vi.waitFor(() => expect(settingWrites(calls)).toEqual([{ scope: "user", key: "memory.recall", value: false }]));
    expect(await screen.findByText(/Memory is off/)).toBeTruthy();
    expect(screen.queryByRole("switch", { name: "Recall related things on its own" })).toBeNull();
  });

  it("switches memory as a whole beside the title of the section", async () => {
    const calls = stubServer();
    page();
    openSection("Memory & knowledge", "Memory");
    fireEvent.click(await screen.findByRole("switch", { name: "Memory" }));
    await vi.waitFor(() => expect(settingWrites(calls)).toEqual([{ scope: "user", key: "memory.enabled", value: false }]));
    openSection("General");
    expect(screen.queryByRole("switch", { name: "Memory" })).toBeNull();
  });
});

it("switches panes and clears a Settings search before closing on Escape", () => {
  stubServer();
  const close = vi.fn();
  render(<SettingsPage theme="light" inspectorOpen save={async () => undefined} onClose={close} />);
  const general = screen.getByRole("tab", { name: "General" });
  fireEvent.keyDown(general, { key: "ArrowDown" });
  expect(screen.getByRole("tab", { name: "Appearance" }).getAttribute("aria-selected")).toBe("true");
  const search = screen.getByRole("searchbox", { name: "Search settings" });
  fireEvent.change(search, { target: { value: "theme" } });
  fireEvent.keyDown(search, { key: "Escape" });
  expect(close).not.toHaveBeenCalled();
  expect((search as HTMLInputElement).value).toBe("");
  expect(document.activeElement).toBe(search);
  fireEvent.keyDown(search, { key: "Escape" });
  expect(close).toHaveBeenCalledTimes(1);
});

it("places About last and renders Loom usage cards, bar chart, and budget meter", async () => {
  const base = view();
  const withBudget: RuntimeSettingsView = {
    ...base,
    settings: [
      ...base.settings,
      setting("llm.monthly_budget", { kind: "int", default: 0, value: 10, user_value: 10, source: "user" }),
      setting("llm.budget_alert", { kind: "bool", default: true, value: true }),
    ],
  };
  stubServer({ settings: [withBudget] });
  const { container } = page();
  const tabs = within(screen.getByRole("navigation")).getAllByRole("tab");
  expect(tabs.at(-1)?.textContent).toBe("About");

  openSection("Usage & billing");
  expect(await screen.findByText("Usage for November 2026")).toBeTruthy();
  expect(container.querySelectorAll(".ustat")).toHaveLength(3);
  expect(screen.getByText("+13% vs last month")).toBeTruthy();
  expect(screen.getByText("In 50K · Out 16K")).toBeTruthy();
  expect(screen.getByText("Avg 14 min")).toBeTruthy();
  expect(container.querySelectorAll(".ubar")).toHaveLength(14);
  const meter = screen.getByRole("progressbar");
  expect(meter.getAttribute("aria-valuenow")).toBe("90");
  expect(screen.getByText(/projected month-end spend is \$11\.25/)).toBeTruthy();
  expect(screen.getByText(/80% of your monthly budget/)).toBeTruthy();

  openSection("About");
  expect(await screen.findByText("v0.1.0 · macOS (arm64)")).toBeTruthy();
});

it("shows no amount when none of the month's requests has a price", async () => {
  stubServer();
  const totals = {
    cost_usd: 0, tokens: 2200, input_tokens: 2000, output_tokens: 200, requests: 21,
    sessions: 7, avg_session_minutes: 1, unknown: 21, reserved_usd: 0, pending: 0,
  };
  vi.spyOn(api, "modelUsage").mockResolvedValue({ month: "2026-12", days: [], totals });
  const { container } = page();
  openSection("Usage & billing");
  expect(await screen.findByText("No price known for these models")).toBeTruthy();
  expect(container.querySelector(".ustat-v")?.textContent).toBe("—");
});

it("toggles an MCP server persistently without a live session and renders model capability icons", async () => {
  const on = mcp([{
    name: "docs", scope: "user", transport: "stdio", command: "npx", args: ["docs"], url: "",
    env: [], headers: [], enabled: true, problem: null, shadowed: false, active: true,
  }]);
  const off = mcp([{
    name: "docs", scope: "user", transport: "stdio", command: "npx", args: ["docs"], url: "",
    env: [], headers: [], enabled: false, problem: null, shadowed: false, active: true,
  }]);
  const calls = stubServer({ mcp: [on, off] });
  const { container } = page();

  openSection("Models");
  fireEvent.click(await screen.findByRole("tab", { name: "Providers" }));
  fireEvent.click(await screen.findByRole("button", { name: /Anthropic/ }));
  expect(screen.getByLabelText("Vision")).toBeTruthy();
  expect(screen.getByLabelText("Tool use")).toBeTruthy();
  expect(screen.getByLabelText("Reasoning")).toBeTruthy();

  openSection("Tools", "MCP");
  const toggle = await screen.findByRole("switch", { name: "Enable docs" });
  expect(toggle.getAttribute("aria-checked")).toBe("true");
  fireEvent.click(toggle);
  expect(await screen.findByText("Disabled")).toBeTruthy();
  expect(container.querySelector(".mcp-server.off")).toBeTruthy();
  expect(writes(calls)).toEqual([
    { url: "/api/v1/settings/mcp/user/docs/enabled", method: "PUT", body: { enabled: false } },
  ]);
});

it("charts tokens when no day has a price", async () => {
  stubServer({ unpricedUsage: true });
  page();
  openSection("Usage & billing");
  const chart = await screen.findByRole("list", { name: "Daily tokens · last 14 days" });
  expect(chart.querySelector(".ubar.today")?.getAttribute("aria-label")).toMatch(/30(,000|k)/i);
});

it("shows detected code editors, disables missing ones, and labels Automatic with the resolved IDE", async () => {
  const base = view();
  const withEditors: RuntimeSettingsView = {
    ...base,
    settings: [
      ...base.settings,
      setting("ui.file_editor", {
        kind: "choice", default: "auto", value: "auto",
        choices: ["auto", "vscode", "cursor", "windsurf", "zed", "sublime"],
      }),
    ],
    editors: { resolved: "cursor", auto: "cursor", installed: ["cursor", "vscode"] },
  };
  stubServer({ settings: [withEditors] });
  page();
  openSection("Appearance");
  const trigger = await screen.findByRole("button", { name: "Code editor" });
  expect(trigger.textContent).toContain("Automatic (Cursor)");
  fireEvent.click(trigger);
  const windsurf = await screen.findByRole("menuitemradio", { name: /Windsurf/ });
  expect((windsurf as HTMLButtonElement).disabled).toBe(true);
  expect(windsurf.textContent).toContain("Not detected");
  const cursor = screen.getByRole("menuitemradio", { name: /^Cursor$/ });
  expect((cursor as HTMLButtonElement).disabled).toBe(false);
});

it("reports inline shortcut conflicts naming the conflicting action and catches the Mod+N alias", async () => {
  const base = view();
  const withShortcuts: RuntimeSettingsView = {
    ...base,
    settings: [
      ...base.settings,
      setting("ui.shortcuts", { kind: "list", default: [], value: [] }),
    ],
  };
  stubServer({ settings: [withShortcuts] });
  page();
  openSection("General", "Shortcuts");
  const palette = await screen.findByRole("button", { name: /Open command palette/ });
  fireEvent.click(palette);
  fireEvent.keyDown(palette, { key: "n", code: "KeyN", ctrlKey: true, metaKey: true });
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("New conversation");
});

it("reverts a provider endpoint edit on Escape without saving or closing Settings", async () => {
  const calls = stubServer();
  const onClose = vi.fn();
  render(<SettingsPage theme="light" inspectorOpen save={async () => undefined} projectId={null} onClose={onClose} />);
  openSection("Models");
  fireEvent.click(await screen.findByRole("tab", { name: "Providers" }));
  fireEvent.click(await screen.findByRole("button", { name: /Anthropic/ }));
  const input = await screen.findByLabelText("Endpoint of Anthropic") as HTMLInputElement;
  fireEvent.change(input, { target: { value: "https://partial.invalid" } });
  fireEvent.keyDown(input, { key: "Escape" });
  expect(input.value).not.toBe("https://partial.invalid");
  expect(onClose).not.toHaveBeenCalled();
  expect(writes(calls)).toEqual([]);
});

import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { setLocale } from "../../../i18n";
import type { MarketPlugin, Marketplace, PluginRow } from "../../../types";
import { KNOWN_MCP } from "./knownMcp";
import { PluginsCard } from "./PluginsCard";
import { programName } from "./pluginText";
import { PluginDrawer } from "./PluginDrawer";
import { usePlugins, type McpConfigState } from "./resources";
import { usePluginInstall } from "./usePluginInstall";
import { useSaveStatus } from "./useRuntimeSettings";

afterEach(() => { cleanup(); setLocale("en"); vi.unstubAllGlobals(); });

const row = (patch: Partial<PluginRow> = {}): PluginRow => ({
  name: "release", version: "1.0", description: "Ship it", enabled: true, source: "me/release", commit: "abc", ref: "",
  about: { "release:notes": "Write release notes" }, skills: ["release:notes"], agents: [], mcp_servers: [], language_servers: [], commands: [], programs: [], unsupported_hooks: [], problems: [], ...patch,
});

function Page({ changed }: { changed: () => void }) {
  const mcp = { data: null, error: "" } as unknown as McpConfigState;
  const plugins = usePlugins(useSaveStatus().run);
  const install = usePluginInstall(() => { plugins.reload(); changed(); });
  const [adding, setAdding] = useState(false);
  return <>
    <button onClick={() => setAdding(true)}>add</button>
    <PluginsCard plugins={plugins} install={install} adding={adding} onAdded={() => setAdding(false)}
      onOpen={vi.fn()} onRemove={vi.fn()} onToggle={({ name }, on) => { void plugins.toggle(name, on); }}
      servers={{ mcp, onAdded: vi.fn() }} />
    {install.shown && <PluginDrawer shown={install.shown} install={install} />}
  </>;
}

/** Answers reads with `rows` and each write with the next of `answers`. */
function show(rows: PluginRow[], answers: unknown[] = [], markets: Marketplace[] = []) {
  const sent: Array<{ url: string; method: string; body: unknown }> = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (!init?.method) return Response.json(url.endsWith("/marketplaces") ? { marketplaces: markets } : { plugins: rows });
    sent.push({ url, method: init.method, body: init.body ? JSON.parse(String(init.body)) : undefined });
    return Response.json(answers.shift());
  }));
  const changed = vi.fn();
  render(<Page changed={changed} />);
  return { sent, changed };
}

it("asks which plugin and whether its programs may run, then installs exactly that", async () => {
  const programs = ["hook pre_tool_use: check"];
  const { sent, changed } = show([], [
    { status: "choose", names: ["one", "two"] }, { status: "confirm", plugin: row(), programs },
    { status: "installed", plugin: row(), plugins: [row()] },
  ]);
  await screen.findByRole("searchbox");
  fireEvent.click(screen.getByText("add"));
  fireEvent.change(screen.getByLabelText("Source"), { target: { value: " me/list " } });
  fireEvent.click(screen.getByText("Install"));
  // No plugin is picked in advance, so a second click on Install cannot bring the wrong one.
  fireEvent.click(await screen.findByLabelText("Which plugin"));
  expect(screen.getByText<HTMLButtonElement>("Install").disabled).toBe(true);
  fireEvent.click(await screen.findByText("one"));
  fireEvent.click(screen.getByText("Install"));
  await screen.findByText("Runs check before a tool is used");
  expect(screen.getByText(programs[0])).toBeTruthy();
  expect(changed).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("Trust and install"));
  await screen.findByText("release was installed");
  expect(sent.map((call) => call.body)).toEqual([
    { source: "me/list", name: "", agreed: [] }, { source: "me/list", name: "one", agreed: [] },
    { source: "me/list", name: "one", agreed: programs, seen: true },
  ]);
  expect(changed).toHaveBeenCalledOnce();
});

it("updates a plugin and switches it off", async () => {
  const { sent } = show([row()], [
    { status: "current" }, { plugins: [row({ enabled: false })] },
  ]);
  expect(await screen.findByText("1 skill")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Actions for release" }));
  fireEvent.click(await screen.findByText("Update"));
  await screen.findByText("release is current");
  fireEvent.click(screen.getByRole("switch"));
  await waitFor(() => expect(screen.getByRole("switch").getAttribute("aria-checked")).toBe("false"));
  expect(sent.map((call) => [call.method, call.url])).toEqual([
    ["POST", "/api/v1/settings/plugins/release/update"], ["PUT", "/api/v1/settings/plugins/release"],
  ]);
});

it("does not offer to update a folder on this computer", async () => {
  show([row({ commit: "", source: "/work/release" })]);
  fireEvent.click(await screen.findByRole("button", { name: "Actions for release" }));
  await screen.findByText("Remove");
  expect(screen.queryByText("Update")).toBeNull();
});

it("says what a plugin starts in the page's language, and still agrees to the line as it was sent", async () => {
  setLocale("zh-CN");
  const programs = ["MCP server release-npm: npx npm-mcp", "hook pre_tool_use: check"];
  const { sent } = show([], [
    { status: "confirm", plugin: row(), programs }, { status: "installed", plugin: row(), programs: [] },
  ]);
  await screen.findByRole("searchbox");
  fireEvent.click(screen.getByText("add"));
  fireEvent.change(screen.getByLabelText("来源"), { target: { value: "me/release" } });
  fireEvent.click(screen.getByRole("button", { name: "安装" }));
  expect(await screen.findByText("MCP 服务器 release-npm：npx npm-mcp")).toBeTruthy();
  expect(screen.getByText("钩子 pre_tool_use：check")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "信任并安装" }));
  await waitFor(() => expect(sent[1]?.body).toMatchObject({ agreed: programs }));
});

const listed = (name: string, patch: Partial<MarketPlugin> = {}): MarketPlugin => ({
  name, title: name, description: `about ${name}`, category: "development", author: "Ann", homepage: "", installs: 0,
  installed: false, unavailable: "", parts: { skills: 1 }, code: "", ...patch,
});
const market = (plugins: MarketPlugin[], patch: Partial<Marketplace> = {}): Marketplace => ({
  name: "official", source: "a/official", official: true, folder: false, updated: Date.now() / 1000, stale: false, problem: "", plugins, ...patch,
});
/** The plugins on the screen, without the servers that stand among them. */
const names = () => [...document.querySelectorAll(".listing-name")].map((item) => item.textContent)
  .filter((name) => !KNOWN_MCP.some(({ title }) => title === name));

it("starts with what is popular, finds by words, and narrows to what plugins bring", async () => {
  const { sent } = show([], [{ parts: { figma: { mcp_servers: 1, skills: 7 } } }], [market([
    listed("lint"), listed("figma", { installs: 1200, parts: null }), listed("empty", { parts: {} }), listed("odd", { parts: { hooks: 2 } }),
  ], { name: "claude-plugins-official" })]);
  await screen.findByText("figma");
  expect(names()).toEqual(["figma"]);
  expect(screen.getByText("Ann · 1.2K installs")).toBeTruthy();
  // It is in another repository, which is asked once it is on the screen.
  expect(await screen.findByText("7 skills")).toBeTruthy();
  expect(sent).toEqual([{ url: "/api/v1/settings/marketplaces/claude-plugins-official/parts", method: "POST", body: { names: ["figma"] } }]);
  fireEvent.click(screen.getByText("Show all 4"));
  expect(names()).toEqual(["figma", "empty", "lint", "odd"]);
  expect(screen.getByText("It has nothing that Wright can use")).toBeTruthy();
  fireEvent.click(screen.getByRole("radio", { name: "Hooks" }));
  expect(names()).toEqual(["odd"]);
  fireEvent.click(screen.getByRole("radio", { name: "Skills" }));
  expect(names()).toEqual(["figma", "lint"]);
  fireEvent.change(screen.getByLabelText("Search plugins and MCP servers"), { target: { value: "ABOUT li" } });
  expect(names()).toEqual(["lint"]);
});

it("says how many plugins a kind may be missing", async () => {
  show([], [{ parts: { far: null } }], [market([listed("near"), listed("far", { parts: null })])]);
  await screen.findByText("near");
  fireEvent.click(screen.getByRole("radio", { name: "Skills" }));
  expect(names()).toEqual(["near"]);
  expect(screen.getByText(/^1 more plugin does not say/)).toBeTruthy();
});

it("switches well-known marketplaces on and off", async () => {
  const official = market([listed("lint")], { name: "claude-plugins-official" });
  const codex = market([listed("mail")], { name: "openai-curated", source: "openai/plugins" });
  const { sent } = show([], [
    { marketplaces: [official, codex] }, { marketplaces: [codex] },
  ], [official]);
  await screen.findByText("lint");
  fireEvent.click(screen.getByRole("button", { name: "Marketplaces" }));
  const row = (name: RegExp) => screen.getByRole("menuitemcheckbox", { name });
  expect(row(/^Claude official/).getAttribute("aria-checked")).toBe("true");
  fireEvent.click(row(/^Codex official/));
  await screen.findByText("mail");
  expect(row(/^Codex official/).getAttribute("aria-checked")).toBe("true");
  fireEvent.click(row(/^Claude official/));
  await waitFor(() => expect(names()).toEqual(["mail"]));
  expect(sent.map((call) => [call.method, call.url, call.body])).toEqual([
    ["POST", "/api/v1/settings/marketplaces", { source: "openai/plugins" }],
    ["DELETE", "/api/v1/settings/marketplaces/claude-plugins-official", undefined],
  ]);
});

it("installs with one click, and asks first when parts do not work here", async () => {
  const plugin = row({ name: "lint", problems: ["themes: Wright does not have these"] });
  const { sent, changed } = show([], [
    { status: "confirm", plugin, programs: [] }, { status: "installed", plugin, plugins: [plugin] },
  ], [market([listed("lint"), listed("npm-one", { unavailable: "npm" })])]);
  expect(await screen.findByText("Not available")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Install lint" }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog.textContent).toContain("Not used: themes: Wright does not have these");
  expect(changed).not.toHaveBeenCalled();
  fireEvent.click(within(dialog).getByText("Install"));
  await screen.findByText("lint was installed");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(sent.map((call) => call.body)).toEqual([
    { source: "a/official", name: "lint", agreed: [] }, { source: "a/official", name: "lint", agreed: [], seen: true },
  ]);
});

it("shows what a plugin brings before anything is installed", async () => {
  const { sent } = show([], [{ plugin: row({ name: "lint", programs: ["MCP server lint: npx lint"] }) }], [market([listed("lint")])]);
  fireEvent.click(await screen.findByText("lint"));
  await screen.findByText("release:notes");
  expect(screen.getByText("Starts lint")).toBeTruthy();
  expect(screen.getByText("Trust and install")).toBeTruthy();
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(sent.map((call) => call.url)).toEqual(["/api/v1/settings/plugins/preview"]);
});

it("gets an old list again, once", async () => {
  const old = market([listed("lint")], { stale: true });
  const { sent } = show([], [{ marketplaces: [old] }], [old]);
  await waitFor(() => expect(sent.map((call) => call.url)).toEqual(["/api/v1/settings/marketplaces/official/refresh"]));
  await screen.findByText("1 plugin");
  expect(sent).toHaveLength(1);
});

it("names the program a command is about, and nothing when that could mislead", () => {
  expect(programName('"/home/me/my plugins/run-hook.cmd" session-start')).toBe("run-hook.cmd");
  expect(programName("python3 -u /p/hooks/check.py --all")).toBe("check.py");
  expect(programName("npx -y @playwright/mcp@latest")).toBe("@playwright/mcp@latest");
  expect(programName("KEY=1 node")).toBe("node");
  for (const command of ["cd /x && rm -rf y", "bash -c 'curl x'", "echo hi | sh", "a $(b)"]) expect(programName(command)).toBe("");
});

it("shows a plugin that was opened before at once, and lets another be opened while one is read", async () => {
  const lint = row({ name: "lint", skills: ["lint:check"], about: {} });
  const waiting: Array<() => void> = [];
  const listings = [listed("lint", { code: "https://github.com/ann/lint/tree/abc", homepage: "https://github.com/ann/lint" }),
    listed("other", { homepage: "https://www.example.test/x" })];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (!init?.method) return Response.json(url.endsWith("/marketplaces") ? { marketplaces: [market(listings)] } : { plugins: [] });
    const { name } = JSON.parse(String(init.body)) as { name: string };
    await new Promise<void>((resolve) => { waiting.push(resolve); });
    return Response.json({ plugin: name === "lint" ? lint : row({ name }) });
  }));
  render(<Page changed={vi.fn()} />);
  const close = () => fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
  fireEvent.click(await screen.findByRole("button", { name: "lint" }));
  // The same repository is named once.
  expect(within(screen.getByRole("dialog")).getAllByRole("link").map((link) => link.textContent)).toEqual(["ann/lint"]);
  expect(screen.getByText("Looking at what it brings…")).toBeTruthy();
  close();
  fireEvent.click(screen.getByRole("button", { name: "other" }));
  expect(screen.getByRole("link").textContent).toBe("example.test");
  waiting[0]();
  await new Promise((resolve) => { setTimeout(resolve, 0); });
  // The answer about the first one does not land in the window of the second.
  expect(screen.queryByText("check")).toBeNull();
  close();
  fireEvent.click(screen.getByRole("button", { name: "lint" }));
  expect(screen.getByText("check")).toBeTruthy();
});

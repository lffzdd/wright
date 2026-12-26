import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { setLocale } from "../../../i18n";
import type { PluginRow } from "../../../types";
import { PluginsCard } from "./PluginsCard";
import { usePlugins } from "./resources";
import { useSaveStatus } from "./useRuntimeSettings";

afterEach(() => { cleanup(); setLocale("en"); vi.unstubAllGlobals(); });

const row = (patch: Partial<PluginRow> = {}): PluginRow => ({
  name: "release", version: "1.0", description: "Ship it", enabled: true, source: "me/release", commit: "abc", ref: "",
  skills: ["release:notes"], agents: [], mcp_servers: [], language_servers: [], programs: [], unsupported_hooks: [], problems: [], ...patch,
});

function Page({ changed }: { changed: () => void }) {
  return <PluginsCard plugins={usePlugins(useSaveStatus().run)} onChanged={changed} />;
}

/** Answers reads with `rows` and each write with the next of `answers`. */
function show(rows: PluginRow[], answers: unknown[] = []) {
  const sent: Array<{ url: string; method: string; body: unknown }> = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (!init?.method) return Response.json({ plugins: rows });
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
  fireEvent.click(await screen.findByText("Add plugin"));
  fireEvent.change(screen.getByLabelText("Source"), { target: { value: " me/list " } });
  fireEvent.click(screen.getByText("Install"));
  // No plugin is picked in advance, so a second click on Install cannot bring the wrong one.
  fireEvent.click(await screen.findByLabelText("Which plugin"));
  expect(screen.getByText<HTMLButtonElement>("Install").disabled).toBe(true);
  fireEvent.click(await screen.findByText("one"));
  fireEvent.click(screen.getByText("Install"));
  await screen.findByText(programs[0]);
  expect(changed).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("Trust and install"));
  await screen.findByText("release was installed");
  expect(sent.map((call) => call.body)).toEqual([
    { source: "me/list", name: "", agreed: [] }, { source: "me/list", name: "one", agreed: [] },
    { source: "me/list", name: "one", agreed: programs },
  ]);
  expect(changed).toHaveBeenCalledOnce();
});

it("shows what a plugin brings, updates it and switches it off", async () => {
  const { sent } = show([row({ unsupported_hooks: ["Setup: Wright has no such event"], problems: ["skill x: the text is empty"] })], [
    { status: "current" }, { plugins: [row({ enabled: false })] },
  ]);
  await screen.findByText("/release:notes");
  expect(screen.getByText(/Setup: Wright has no such event/)).toBeTruthy();
  expect(screen.getByText("Not used: skill x: the text is empty")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /release/ }));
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
  fireEvent.click(await screen.findByRole("button", { name: /release/ }));
  await screen.findByText("Remove");
  expect(screen.queryByText("Update")).toBeNull();
});

it("says what a plugin starts in the page's language, and still agrees to the line as it was sent", async () => {
  setLocale("zh-CN");
  const programs = ["MCP server release-npm: npx npm-mcp", "hook pre_tool_use: check"];
  const { sent } = show([], [
    { status: "confirm", plugin: row(), programs }, { status: "installed", plugin: row(), programs: [] },
  ]);
  fireEvent.click(await screen.findByRole("button", { name: "添加插件" }));
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "me/release" } });
  fireEvent.click(screen.getByRole("button", { name: "安装" }));
  expect(await screen.findByText("MCP 服务器 release-npm：npx npm-mcp")).toBeTruthy();
  expect(screen.getByText("钩子 pre_tool_use：check")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "信任并安装" }));
  await waitFor(() => expect(sent[1]?.body).toMatchObject({ agreed: programs }));
});

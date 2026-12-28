import type {
  Marketplace, McpConfigView, McpListing, McpServerForm, PluginOutcome, PluginParts, PluginRow, SettingScope,
} from "../types";
import { json, settingsPath } from "./request";

/** Plugins, their marketplaces and MCP servers, as part of `api`. */
export const extensionsApi = {
  plugins: () => json<{ plugins: PluginRow[] }>("/api/v1/settings/plugins"),
  installPlugin: (body: { source: string; name?: string; agreed?: string[]; seen?: boolean }) =>
    json<PluginOutcome>("/api/v1/settings/plugins", { method: "POST", body: JSON.stringify(body) }),
  previewPlugin: (body: { source: string; name: string }) =>
    json<{ plugin: PluginRow }>("/api/v1/settings/plugins/preview", { method: "POST", body: JSON.stringify(body) }),
  marketplaces: () => json<{ marketplaces: Marketplace[] }>("/api/v1/settings/marketplaces"),
  addMarketplace: (source: string) =>
    json<{ marketplaces: Marketplace[] }>("/api/v1/settings/marketplaces", { method: "POST", body: JSON.stringify({ source }) }),
  refreshMarketplace: (name: string) =>
    json<{ marketplaces: Marketplace[] }>(`/api/v1/settings/marketplaces/${encodeURIComponent(name)}/refresh`, { method: "POST" }),
  removeMarketplace: (name: string) =>
    json<{ marketplaces: Marketplace[] }>(`/api/v1/settings/marketplaces/${encodeURIComponent(name)}`, { method: "DELETE" }),
  /** What is in some plugins of a list; null for one that could not be reached. */
  pluginParts: (market: string, names: string[]) => json<{ parts: Record<string, PluginParts | null> }>(
    `/api/v1/settings/marketplaces/${encodeURIComponent(market)}/parts`, { method: "POST", body: JSON.stringify({ names }) }),
  updatePlugin: (name: string, agreed: string[]) =>
    json<PluginOutcome>(`/api/v1/settings/plugins/${encodeURIComponent(name)}/update`, { method: "POST", body: JSON.stringify({ agreed }) }),
  setPluginEnabled: (name: string, enabled: boolean) =>
    json<{ plugins: PluginRow[] }>(`/api/v1/settings/plugins/${encodeURIComponent(name)}`, { method: "PUT", body: JSON.stringify({ enabled }) }),
  removePlugin: (name: string) =>
    json<{ plugins: PluginRow[] }>(`/api/v1/settings/plugins/${encodeURIComponent(name)}`, { method: "DELETE" }),
  searchMcpRegistry: (query: string) =>
    json<{ servers: McpListing[] }>(`/api/v1/settings/mcp-registry?search=${encodeURIComponent(query)}`),
  mcpConfig: (projectId: string | null) => json<McpConfigView>(`${settingsPath(projectId)}/mcp`),
  saveMcpServer: (projectId: string | null, name: string, body: McpServerForm) => json<McpConfigView>(`${settingsPath(projectId)}/mcp/${encodeURIComponent(name)}`, { method: "PUT", body: JSON.stringify(body) }),
  setMcpServerEnabled: (projectId: string | null, scope: SettingScope, name: string, enabled: boolean) =>
    json<McpConfigView>(
      `${settingsPath(projectId)}/mcp/${encodeURIComponent(scope)}/${encodeURIComponent(name)}/enabled`,
      { method: "PUT", body: JSON.stringify({ enabled }) },
    ),
  approveMcpServer: (projectId: string | null, name: string, approved: boolean) => json<McpConfigView>(
    `${settingsPath(projectId)}/mcp/${encodeURIComponent(name)}/trust`,
    { method: "PUT", body: JSON.stringify({ approved }) },
  ),
  checkMcp: (projectId: string | null, scope: SettingScope, name: string, authenticate: boolean) =>
    json<{ status: string; tool_count: number; log: string[]; error?: string | null }>(
      `${settingsPath(projectId)}/mcp/${scope}/${encodeURIComponent(name)}/check?authenticate=${authenticate}`,
      { method: "POST" },
    ),
  removeMcpServer: (projectId: string | null, scope: SettingScope, name: string) => json<McpConfigView>(`${settingsPath(projectId)}/mcp/${encodeURIComponent(scope)}/${encodeURIComponent(name)}`, { method: "DELETE" }),
};

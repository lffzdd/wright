import { describe, expect, it } from "vitest";
import type { ModelOverview } from "../../types";
import { groupModelRows, modelRows } from "./modelGroups";

const provider = (id: string, name: string, status: string) => ({
  id, name, status, base_url: "", key_env: "", protocol: "chat", builtin: true, enabled: true, sign_in: "",
  needs_base_url: false, credential: "api_key", key_set: true, protocol_in_use: "chat", listed: null,
});
const model = (ref: string, name: string, providerId: string) => ({
  ref, name, provider: providerId, context_window: 1_000_000, preset: true,
  price: { input: 1, output: 2, cache_read: null }, source: "catalog" as const,
});
const overview = {
  config: { path: "", error: null },
  providers: [provider("openai", "OpenAI", "ready"), provider("deepseek", "DeepSeek", "ready"),
    provider("google", "Google", "needs_key")],
  models: [model("gpt-6-luna", "gpt-6-luna", "openai"), model("deepseek-v4-pro", "deepseek-v4-pro", "deepseek"),
    model("gemini-3.5-flash-lite", "gemini-3.5-flash-lite", "google")],
  templates: [],
} as unknown as ModelOverview;

describe("model groups shared by every picker", () => {
  it("puts a model the catalog lacks under the provider its name starts with", () => {
    const [flash] = modelRows(overview, ["deepseek-v4-flash"]);
    expect(flash).toMatchObject({ providerId: "deepseek", providerName: "DeepSeek", name: "deepseek-v4-flash" });
    const groups = groupModelRows(overview, modelRows(overview, ["deepseek-v4-pro", "deepseek-v4-flash"]), "Other");
    expect(groups.map(({ name, rows }) => [name, rows.map((row) => row.name)])).toEqual([
      ["DeepSeek", ["deepseek-v4-pro", "deepseek-v4-flash"]],
    ]);
  });

  it("orders ready providers first, then unconfigured prefixes, then the rest", () => {
    const refs = ["mystery", "local/llama-4", "gemini-3.5-flash-lite", "deepseek-v4-pro", "gpt-6-luna"];
    const names = groupModelRows(overview, modelRows(overview, refs), "Other").map(({ name }) => name);
    expect(names).toEqual(["OpenAI", "DeepSeek", "Google", "local", "Other"]);
  });

  it("lists a model once however it is spelled", () => {
    expect(modelRows(overview, ["gpt-6-luna", "openai/gpt-6-luna", " gpt-6-luna "])).toHaveLength(1);
  });
});

import { describe, expect, it, vi } from "vitest";
import type { ModelOverview } from "../../types";
import type { MenuEntry } from "../ui/Menu";
import { buildComposerModelMenu } from "./buildModelMenu";

function isRow(entry: MenuEntry): entry is Extract<MenuEntry, { label: string }> {
  return typeof entry === "object" && entry !== null && "label" in entry;
}

const overview: ModelOverview = {
  config: { path: "/cfg", error: null },
  providers: [{ id: "openai", name: "OpenAI", base_url: "https://api.openai.com/v1", key_env: "OPENAI", protocol: "responses", builtin: true, enabled: true, sign_in: "", needs_base_url: false, status: "ready", credential: "api_key", key_set: true, protocol_in_use: "responses", listed: null }],
  models: [{
    ref: "gpt-4o", name: "GPT-4o", provider: "openai", context_window: 128000,
    preset: true, price: { input: 2.5, output: 10, cache_read: null }, source: "catalog",
  }],
  templates: [],
};

describe("buildComposerModelMenu", () => {
  const tr = (key: string) => key;

  it("groups by provider and adds manage action", () => {
    const pick = vi.fn();
    const openSettings = vi.fn();
    const items = buildComposerModelMenu(["gpt-4o"], "gpt-4o", overview, tr, pick, openSettings);
    expect(items.some((row) => typeof row === "object" && "section" in row && row.section === "OpenAI")).toBe(true);
    const row = items.find((entry): entry is Extract<MenuEntry, { label: string }> => isRow(entry) && entry.label === "GPT-4o");
    expect(row).toBeDefined();
    expect(row!.hint?.includes("web.model_menu.ctx")).toBe(true);
    const tail = items.at(-1);
    expect(tail && isRow(tail) && tail.label).toBe("web.settings.manage_models");
    expect(openSettings).not.toHaveBeenCalled();
  });
});
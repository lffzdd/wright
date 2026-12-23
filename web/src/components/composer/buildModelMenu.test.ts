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
    expect(row!.hint).toBe("128K web.model_menu.ctx · $2.5 / $10");
    const tail = items.at(-1);
    expect(tail && isRow(tail) && tail.label).toBe("web.settings.manage_models");
    expect(openSettings).not.toHaveBeenCalled();
  });

  it("offers the reasoning effort of this conversation when the model takes one", () => {
    const pick = vi.fn();
    const rows = (effort?: Parameters<typeof buildComposerModelMenu>[6]) =>
      buildComposerModelMenu(["gpt-4o"], "gpt-4o", overview, tr, vi.fn(), undefined, effort).filter(isRow);
    expect(rows().map((row) => row.label)).toEqual(["GPT-4o"]);
    const efforts = rows({ current: "high", pick }).slice(1);
    expect(efforts.filter((row) => row.checked).map((row) => row.label)).toEqual(["web.setting.choice.llm.reasoning_effort.high"]);
    efforts.at(-1)?.onSelect?.();
    expect(pick).toHaveBeenCalledWith("max");
  });

  it("groups models the catalog does not know under their provider prefix", () => {
    const pick = vi.fn();
    const items = buildComposerModelMenu(["local/llama-4", "local/qwen-4", "odd-model"], "local/qwen-4", undefined, tr, pick);
    const shape = items.map((entry) => {
      if (typeof entry === "object" && "section" in entry) return `[${entry.section}]`;
      return isRow(entry) ? entry.label : entry;
    });
    expect(shape).toEqual(["[local]", "llama-4", "qwen-4", "[web.model_menu.other]", "odd-model"]);
    const qwen = items.find((entry) => isRow(entry) && entry.label === "qwen-4");
    expect(qwen && isRow(qwen) && qwen.checked).toBe(true);
    if (qwen && isRow(qwen)) qwen.onSelect?.();
    expect(pick).toHaveBeenCalledWith("local/qwen-4");
  });

  it("marks each model with its provider, inferring it for models the catalog does not list", () => {
    const items = buildComposerModelMenu(["gpt-4o", "local/llama-4", "openai-mini", "odd-model"], "gpt-4o", overview, tr, vi.fn());
    const provider = (label: string) => {
      const row = items.find((entry) => isRow(entry) && entry.label === label);
      const icon = row && isRow(row) ? row.icon as { props?: { providerId?: string } } : undefined;
      return icon?.props?.providerId;
    };
    expect(provider("GPT-4o")).toBe("openai");
    expect(provider("llama-4")).toBe("local");
    expect(provider("openai-mini")).toBe("openai");
    expect(provider("odd-model")).toBe("");
    const sections = items.filter((entry) => typeof entry === "object" && "section" in entry).map((entry) => (entry as { section: string }).section);
    expect(sections).toEqual(["OpenAI", "local", "web.model_menu.other"]);
  });

  it("shows a current model that is no longer offered, but not as a choice", () => {
    const items = buildComposerModelMenu(["local/llama-4"], "gpt-4o", overview, tr, vi.fn());
    const current = items.find((entry) => isRow(entry) && entry.label === "GPT-4o");
    expect(current && isRow(current) && current.checked).toBe(true);
    expect(current && isRow(current) && current.disabled).toBe(true);
    expect(current && isRow(current) && current.hint).toBe("web.models.choice_unavailable");
    const offered = items.find((entry) => isRow(entry) && entry.label === "llama-4");
    expect(offered && isRow(offered) && offered.disabled).toBeFalsy();
  });

  it("preserves backend model ordering within a provider instead of demoting newer non-preset models", () => {
    const ordered: ModelOverview = {
      ...overview,
      models: [
        {
          ref: "openai/gpt-6.3-astra", name: "gpt-6.3-astra", provider: "openai", context_window: 272000,
          preset: false, price: { input: 8, output: 40, cache_read: 0.4 }, source: "listed",
        },
        {
          ref: "gpt-6.2-astra", name: "gpt-6.2-astra", provider: "openai", context_window: 272000,
          preset: true, price: { input: 8, output: 40, cache_read: 0.4 }, source: "listed",
        },
      ],
    };
    const items = buildComposerModelMenu(["openai/gpt-6.3-astra", "gpt-6.2-astra"], "gpt-6.2-astra", ordered, tr, vi.fn());
    const labels = items.filter(isRow).map((entry) => entry.label);
    expect(labels).toEqual(["gpt-6.3-astra", "gpt-6.2-astra"]);
  });
});

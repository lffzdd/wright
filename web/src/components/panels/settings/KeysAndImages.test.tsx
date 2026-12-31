import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { setLocale, t } from "../../../i18n";
import type { ModelOverview, RuntimeSetting, SecretsView } from "../../../types";
import type { SectionContext } from "./entries";
import { imageEntries, kindModelEntry } from "./kindModels";
import { keyStorageEntries } from "./KeyStorage";
import { SettingRow } from "./fields";

setLocale("en");
afterEach(cleanup);

const providers = (patch = {}) => [
  { id: "sf", name: "SiliconFlow", status: "ready", credential: "api_key", key_set: true },
  { id: "openai", name: "OpenAI", status: "ready", credential: "chatgpt", key_set: false, ...patch },
];

function context(values: Record<string, string>, models: Partial<ModelOverview> = {}, secrets?: SecretsView) {
  const save = vi.fn(async () => true);
  const move = vi.fn(async () => true);
  const choices: Record<string, string[]> = {
    "images.quality": ["auto", "low", "medium", "high"], "keys.storage": ["keychain", "file"],
  };
  const item = (key: string): RuntimeSetting => ({
    key, kind: choices[key] ? "choice" : "str", choices: choices[key] ?? [], minimum: null, description: "",
    default: choices[key]?.[0] ?? "", value: values[key] ?? choices[key]?.[0] ?? "", source: "user",
    user_value: values[key] ?? null, project_value: null, env: [], env_override: false, env_set: null, scopes: ["user"],
  });
  const field = { save, scope: "user", projectId: null } as never;
  const openSection = vi.fn();
  const ctx = {
    openSection,
    tr: t, field, runtime: { item, view: { models: { providers: providers(), models: [], ...models } } },
    secrets: { data: secrets, move },
    row: (key: string, extra = {}, group?: string) => ({
      id: key, group, terms: "", node: <SettingRow item={item(key)} ctx={field} {...extra} />,
    }),
  } as unknown as SectionContext;
  return { ctx, save, move, openSection };
}

const show = (entries: ReturnType<typeof imageEntries>) =>
  render(<>{entries.map((entry) => <div key={entry.id}>{entry.node}</div>)}</>);

it("offers the image models of the providers, and says when a sign-in does not cover them", () => {
  show(imageEntries(context({}).ctx, "media"));
  expect(screen.getByRole("button", { name: "Image model" }).textContent).toContain("No such model yet");
  fireEvent.click(screen.getByRole("button", { name: "Image model" }));
  expect(screen.getByText(/signed in to OpenAI covers chat models only/)).toBeTruthy();
  cleanup();
  const { ctx, save, openSection } = context({}, { image_models: ["sf/Kwai-Kolors/Kolors"] });
  show(imageEntries(ctx, "media"));
  expect(screen.queryByText(/signed in to OpenAI/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Image model" }));
  expect(screen.getByText("SiliconFlow")).toBeTruthy();
  expect(screen.getByRole("menuitemradio", { name: /Not used/ }).getAttribute("aria-checked")).toBe("true");
  expect(screen.getByRole("menuitem", { name: "Enter a model name…" })).toBeTruthy();
  fireEvent.click(screen.getByRole("menuitemradio", { name: /Kwai-Kolors\/Kolors/ }));
  expect(save).toHaveBeenCalledWith("images.model", "sf/Kwai-Kolors/Kolors", "user");
  fireEvent.click(screen.getByRole("button", { name: "Image model" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Manage providers and models" }));
  expect(openSection).toHaveBeenCalledWith("models", "providers");
});

it("names the model in use even when no provider lists it, and says what is wrong with its provider", () => {
  const { ctx } = context({ "knowledge.rerank_model": "gone/bge-reranker" });
  show([kindModelEntry(ctx, "knowledge.rerank_model")!]);
  expect(screen.getByRole("button", { name: "Knowledge rerank model" }).textContent).toContain("bge-reranker");
  expect(screen.getByText("There is no provider named gone.")).toBeTruthy();
});

it("shows the quality only for a model that has the choice", () => {
  const listed = { image_models: ["sf/a", "sf/b"], image_qualities: { "sf/b": ["auto", "high"] } };
  expect(imageEntries(context({ "images.model": "sf/a" }, listed).ctx, "media").map((entry) => entry.id)).toEqual(["images.model"]);
  expect(imageEntries(context({ "images.model": "sf/b" }, listed).ctx, "media")).toHaveLength(2);
  // One typed in by hand may have it.
  expect(imageEntries(context({ "images.model": "openai/gpt-image-9" }, listed).ctx, "media")).toHaveLength(2);
});

const kept = (source: "file" | "keychain", rest: Partial<SecretsView> = {}): SecretsView => ({
  path: "/h/.env", keychain: "macos", storage: "keychain",
  secrets: [{ name: "A_KEY", group: "models", source }, { name: "B_KEY", group: "models", source: "missing" }], ...rest,
});

it("moves the keys that are not where new ones go", () => {
  const { ctx, move } = context({}, {}, kept("file"));
  show(keyStorageEntries(ctx));
  expect(screen.getByText("Keys still in the file: 1")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Move to the keychain" }));
  expect(move).toHaveBeenCalledWith("keychain");
  cleanup();
  show(keyStorageEntries(context({ "keys.storage": "file" }, {}, kept("keychain")).ctx));
  expect(screen.getByRole("button", { name: "Move to the file" })).toBeTruthy();
});

it("says which keys did not move, and nothing where there is no keychain", () => {
  show(keyStorageEntries(context({}, {}, kept("file", { failed: { A_KEY: "locked" } })).ctx));
  expect(screen.getByRole("alert").textContent).toContain("A_KEY (locked)");
  expect(keyStorageEntries(context({}, {}, kept("file", { keychain: "" })).ctx)).toEqual([]);
});

it("offers local image tools without a provider key or API quality setting", () => {
  const { ctx, save } = context({ "images.model": "cli/codex" });
  const rows = imageEntries(ctx, "media");
  expect(rows).toHaveLength(1);
  show(rows);
  const button = screen.getByRole("button", { name: "Image model" });
  expect(button.textContent).toContain("Codex CLI");
  fireEvent.click(button);
  fireEvent.click(screen.getByRole("menuitemradio", { name: /Antigravity CLI/ }));
  expect(save).toHaveBeenCalledWith("images.model", "cli/agy", "user");
});

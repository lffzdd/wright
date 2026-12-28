import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { setLocale, t } from "../../../i18n";
import type { ModelOverview, RuntimeSetting, SecretsView } from "../../../types";
import type { SectionContext } from "./entries";
import { imageEntries } from "./ImageModel";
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
  const ctx = {
    tr: t, field, runtime: { item, view: { models: { providers: providers(), ...models } } },
    secrets: { data: secrets, move },
    row: (key: string, extra = {}, group?: string) => ({
      id: key, group, terms: "", node: <SettingRow item={item(key)} ctx={field} {...extra} />,
    }),
  } as unknown as SectionContext;
  return { ctx, save, move };
}

const show = (entries: ReturnType<typeof imageEntries>) =>
  render(<>{entries.map((entry) => <div key={entry.id}>{entry.node}</div>)}</>);

it("offers the image models of the providers and says a sign-in does not cover images", () => {
  const { ctx } = context({}, { image_models: ["sf/Kwai-Kolors/Kolors"] });
  show(imageEntries(ctx));
  expect(screen.getByText(/signed in to OpenAI does not cover images/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Image model" }));
  expect(screen.getByRole("menuitemradio", { name: /Kolors · SiliconFlow/ })).toBeTruthy();
  expect(screen.getByRole("menuitem", { name: "Enter a model name…" })).toBeTruthy();
});

it("shows the quality only for a model that has the choice", () => {
  const listed = { image_models: ["sf/a", "sf/b"], image_qualities: { "sf/b": ["auto", "high"] } };
  expect(imageEntries(context({ "images.model": "sf/a" }, listed).ctx).map((entry) => entry.id)).toEqual(["images.model"]);
  expect(imageEntries(context({ "images.model": "sf/b" }, listed).ctx)).toHaveLength(2);
  // One typed in by hand may have it.
  expect(imageEntries(context({ "images.model": "openai/gpt-image-9" }, listed).ctx)).toHaveLength(2);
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

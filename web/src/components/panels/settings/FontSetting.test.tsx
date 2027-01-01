import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../../api";
import * as fonts from "../../../app/fonts";
import { setLocale } from "../../../i18n";
import type { RuntimeSetting } from "../../../types";
import { FontSetting } from "./FontSetting";

const setting = (key: string, value: string, fallback: string, choices: string[] = []): RuntimeSetting => ({
  key, kind: choices.length ? "choice" : "str", choices, minimum: null, description: "", default: fallback, value,
  source: value === fallback ? "default" : "user", user_value: value === fallback ? null : value, project_value: null,
  env: [], env_override: false, env_set: null, scopes: ["user"],
});
const save = vi.fn(() => Promise.resolve(true));
const show = (font = "jetbrains", size = "13") => render(<FontSetting kind="code"
  font={setting("ui.mono_font", font, "jetbrains")} size={setting("ui.code_size", size, "13", ["11", "13", "18"])}
  ctx={{ save, showKeys: false, hasProject: false }} />);
const names = () => screen.getAllByRole("menuitemradio").map((row) => row.querySelector(".menu-label")?.textContent);

beforeEach(() => {
  setLocale("en");
  save.mockClear();
  vi.spyOn(api, "fonts").mockResolvedValue({ families: ["Arial", "Menlo", "Monaco", "Not here", "Sarasa Mono SC"] });
  vi.spyOn(fonts, "measureFonts").mockImplementation((families) => new Map(families.map((family) =>
    [family, { present: family !== "Not here", fixed: family !== "Arial" }])));
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("offers the default, the good ones and then the rest, of which code takes those with even letters", async () => {
  show();
  expect(api.fonts).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Code and terminal" }));
  await screen.findByText("All installed");
  expect(names()).toEqual(["JetBrains Mono (default)", "System monospace", "Menlo", "Sarasa Mono SC", "Monaco"]);
  // By the name people know it by.
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "更纱" } });
  expect(names()).toEqual(["Sarasa Mono SC"]);
  fireEvent.click(screen.getByRole("menuitemradio"));
  expect(save).toHaveBeenCalledWith("ui.mono_font", "Sarasa Mono SC", "user");
});

it("goes back to the default font and size at once, and only offers it when they differ", () => {
  const { unmount } = show();
  expect(screen.queryByRole("button", { name: /Reset/ })).toBeNull();
  unmount();
  show("Menlo", "18");
  fireEvent.click(screen.getByRole("button", { name: "Reset Code and terminal to the default" }));
  expect(save.mock.calls).toEqual([["ui.mono_font", null, "user"], ["ui.code_size", null, "user"]]);
});

it("says so when this browser cannot use the font", () => {
  const { container } = show("Not here");
  expect(within(container).getByText(/cannot use this font/)).toBeTruthy();
});

it("writes a name into the styles as one font, whatever is in it", () => {
  expect(fonts.fontStack("code", "jetbrains")).toBe("var(--font-mono-default)");
  expect(fonts.fontStack("code", 'A"; x')).toBe('"A; x", var(--font-mono-default)');
});

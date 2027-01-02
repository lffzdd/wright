import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setLocale, t } from "../../i18n";
import type { RuntimeSettingsView, SessionSummary } from "../../types";
import { MenuPopover } from "../ui/Menu";
import { EffortSlider } from "./EffortSlider";
import { draftEffort, effortNames, effortOf, type Effort } from "./effort";

beforeEach(() => setLocale("en"));
afterEach(cleanup);

const show = (effort: Effort) => {
  const pick = vi.fn();
  render(<EffortSlider effort={effort} pick={pick} />);
  const slider = screen.getByRole("slider");
  const move = (to: number) => {
    fireEvent.change(slider, { target: { value: String(to) } });
    fireEvent.pointerUp(slider);
  };
  return { pick, slider, move };
};

it("stands at the model's own level until another is chosen", () => {
  const { pick, slider, move } = show({ current: "default", levels: ["low", "medium", "xhigh"], standard: "medium" });
  expect(slider.getAttribute("aria-valuetext")).toBe("Medium · default");
  move(2);
  expect(pick).toHaveBeenLastCalledWith("xhigh");
});

it("goes back to the default when its level is picked", () => {
  const { pick, move } = show({ current: "low", levels: ["low", "medium"], standard: "medium" });
  move(1);
  expect(pick).toHaveBeenLastCalledWith("default");
});

it("keeps a stop for a default that is not published", () => {
  const { pick, slider, move } = show({ current: "default", levels: ["low", "high"], standard: "" });
  expect(slider.getAttribute("max")).toBe("2");
  expect(slider.getAttribute("aria-valuetext")).toBe("Default (level not known)");
  fireEvent.pointerUp(slider);
  expect(pick).not.toHaveBeenCalled();
  move(1);
  expect(pick).toHaveBeenLastCalledWith("low");
});

it("stays below a menu's items, with settings in its header", () => {
  const settings = vi.fn(), close = vi.fn();
  render(<MenuPopover anchor={{ left: 0, right: 10, top: 0, bottom: 10 }} onClose={close} header="Model"
    items={[{ label: "gpt", onSelect: vi.fn() }]} headerAction={{ label: "Manage", icon: null, onSelect: settings }}
    footer={<EffortSlider effort={{ current: "default", levels: ["low", "high"], standard: "low" }} pick={vi.fn()} />} />);
  screen.getByRole("menuitem", { name: "gpt" }).focus();
  fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
  expect(document.activeElement).toBe(screen.getByRole("slider"));
  fireEvent.click(screen.getByRole("button", { name: "Manage" }));
  expect(settings).toHaveBeenCalled();
  expect(close).toHaveBeenCalled();
});

it("offers a new conversation the levels of the model it starts with", () => {
  const view = {
    settings: [{ key: "llm.reasoning_effort", value: "medium" }],
    models: { providers: [], models: [
      { ref: "a", name: "a", provider: "p", efforts: ["low", "high"], default_effort: "high" },
      { ref: "b", name: "b", provider: "p" },
    ] },
  } as unknown as RuntimeSettingsView;
  expect(draftEffort(view, "a")).toEqual({ current: "low", levels: ["low", "high"], standard: "high" });
  expect(draftEffort(view, "a", "max")?.current).toBe("high");
  expect(draftEffort(view, "b")).toBeUndefined();
});

it.each([
  ["default", "medium", "Medium", "Medium · default"],
  ["high", "medium", "High", "High"],
  ["default", "", "Default", "Default (level not known)"],
] as const)("names the level in use: %s with %j as the model's own", (current, standard, name, full) => {
  const levels = ["low", "medium", "high"] as Effort["levels"];
  expect(effortNames({ current, levels, standard }, t)).toEqual({ name, full });
});

it("keeps the effort of a conversation that is only shown, as after a restart", () => {
  const view = {
    settings: [{ key: "llm.reasoning_effort", value: "default" }],
    models: {
      providers: [], models: [{ ref: "a", name: "a", provider: "p", efforts: ["low", "high"], default_effort: "low" }],
    },
  } as unknown as RuntimeSettingsView;
  const shown = (effort?: "high") => effortOf({ session_id: "s", model: "a", reasoning_effort: effort } as SessionSummary, view);
  expect(shown()).toEqual({ current: "default", levels: ["low", "high"], standard: "low" });
  expect(shown("high")?.current).toBe("high");
  expect(effortOf({ session_id: "s", model: "a", takes_effort: false } as SessionSummary, view)).toBeUndefined();
});

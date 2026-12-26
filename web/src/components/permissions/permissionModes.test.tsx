import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { setLocale, t } from "../../i18n";
import { CapabilityTopbar } from "../panels/CapabilityTopbar";
import { permissionModeIconName } from "./permissionModes";

afterEach(() => { cleanup(); setLocale("en"); });

describe("permissionModeIconName", () => {
  it("uses distinct canonical icons and marks bypass with a warning glyph", () => {
    expect(permissionModeIconName("default")).toBe("shield");
    expect(permissionModeIconName("acceptEdits")).toBe("edit");
    expect(permissionModeIconName("auto")).toBe("eye");
    expect(permissionModeIconName("bypass")).toBe("alert");
    expect(permissionModeIconName("plan")).toBe("compass");
    expect(permissionModeIconName("unknown")).toBe("shield");
  });
});

describe("CapabilityTopbar", () => {
  it("shows a back action with the current session context and invokes onBack", () => {
    const onBack = vi.fn();
    render(<CapabilityTopbar railToggle={<button type="button">Menu</button>}
      sessionTitle="Fix login" onBack={onBack} />);
    const back = screen.getByRole("button", { name: "Back to chat" });
    expect(screen.getByText("Fix login")).toBeTruthy();
    fireEvent.click(back);
    expect(onBack).toHaveBeenCalledOnce();
  });

  it("falls back to a generic chat label when no session is open", () => {
    setLocale("zh-CN");
    render(<CapabilityTopbar railToggle={null} onBack={() => undefined} />);
    expect(screen.getByRole("button", { name: "返回对话" })).toBeTruthy();
  });
});

describe("shortcut platform formatting", () => {
  it("replaces Mac command-enter on non-Mac platforms", () => {
    const spy = vi.spyOn(navigator, "platform", "get").mockReturnValue("Win32");
    expect(t("web.shortcut_key", { key: "↵" })).toBe("Ctrl+↵");
    expect(t("web.shortcut_key", { key: "K" })).toBe("Ctrl+K");
    spy.mockRestore();
  });
});

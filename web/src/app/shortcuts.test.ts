import { afterEach, describe, expect, it } from "vitest";
import { formatShortcut, resolvedShortcut } from "./shortcuts";

const originalPlatform = Object.getOwnPropertyDescriptor(Navigator.prototype, "platform");

function setPlatform(value: string) {
  Object.defineProperty(Navigator.prototype, "platform", { configurable: true, get: () => value });
}

afterEach(() => {
  if (originalPlatform) Object.defineProperty(Navigator.prototype, "platform", originalPlatform);
});

describe("shortcut formatting", () => {
  it("formats compact glyph combinations on macOS", () => {
    setPlatform("MacIntel");
    expect(formatShortcut("Mod+KeyK")).toBe("⌘K");
    expect(formatShortcut("Mod+Backquote")).toBe("⌘`");
    expect(formatShortcut("Shift+Tab")).toBe("⇧Tab");
    expect(formatShortcut("Mod+Enter")).toBe("⌘Enter");
    expect(formatShortcut("Mod+Enter", true)).toBe("⌘↵");
    expect(resolvedShortcut("palette", { palette: "Mod+KeyP" })).toBe("⌘P");
  });

  it("joins modifier labels with + on Windows and Linux", () => {
    setPlatform("Win32");
    expect(formatShortcut("Mod+KeyK")).toBe("Ctrl+K");
    expect(formatShortcut("Mod+Backquote")).toBe("Ctrl+`");
    expect(formatShortcut("Shift+Tab")).toBe("Shift+Tab");
    expect(formatShortcut("Mod+Enter")).toBe("Ctrl+Enter");
    expect(resolvedShortcut("terminal")).toBe("Ctrl+`");
    expect(resolvedShortcut("aside", { aside: "Alt+KeyA" })).toBe("Alt+A");
  });
});

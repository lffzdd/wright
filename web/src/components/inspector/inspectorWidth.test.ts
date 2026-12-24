import { describe, expect, it } from "vitest";
import { clampInspectorWidth, defaultInspectorWidth, fitInspectorWidth, parseInspectorWidth } from "./inspectorWidth";

describe("inspectorWidth", () => {
  it("picks responsive defaults", () => {
    expect(defaultInspectorWidth(1440)).toBe(440);
    expect(defaultInspectorWidth(1280)).toBe(300);
  });

  it("clamps drag widths against viewport", () => {
    expect(clampInspectorWidth(200, 1200)).toBe(280);
    expect(clampInspectorWidth(900, 1200)).toBe(540);
    expect(clampInspectorWidth(420, 1200)).toBe(420);
    expect(clampInspectorWidth(900, 1440)).toBe(648);
    expect(clampInspectorWidth(900, 1920)).toBe(800);
  });

  it("leaves the conversation room in a smaller window", () => {
    expect(fitInspectorWidth(655, 1920, 304)).toBe(655);
    expect(fitInspectorWidth(655, 1280, 304)).toBe(496);
    expect(fitInspectorWidth(655, 1280, 0)).toBe(655);
    expect(fitInspectorWidth(655, 1030, 304)).toBe(280);
  });

  it("parses stored preferences", () => {
    expect(parseInspectorWidth(360)).toBe(360);
    expect(parseInspectorWidth(800)).toBe(800);
    expect(parseInspectorWidth(200)).toBeNull();
    expect(parseInspectorWidth(801)).toBeNull();
    expect(parseInspectorWidth("360")).toBeNull();
  });
});

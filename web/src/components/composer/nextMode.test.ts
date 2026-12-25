import { describe, expect, it } from "vitest";
import { nextMode } from "./nextMode";

describe("Shift+Tab", () => {
  it.each([
    ["agent", "default", false, { permission_mode: "acceptEdits" }],
    ["agent", "acceptEdits", false, { interaction_mode: "plan" }],
    ["plan", "acceptEdits", false, { interaction_mode: "agent", permission_mode: "default" }],
    ["plan", "bypass", false, { interaction_mode: "agent", permission_mode: "bypass" }],
    ["agent", "acceptEdits", true, { permission_mode: "default" }],
  ])("from %s and %s, working: %s", (interaction, permission, working, change) => {
    expect(nextMode(interaction, permission, working)).toEqual(change);
  });
});

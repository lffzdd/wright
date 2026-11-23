import { describe, expect, it } from "vitest";
import { placeMenu } from "./menuPosition";

describe("placeMenu", () => {
  const anchor = { left: 100, right: 180, top: 400, bottom: 430 };
  const size = { width: 260, height: 200 };

  it("opens above the anchor when placement is above and there is room", () => {
    const { top } = placeMenu(anchor, size, "start", "above");
    expect(top).toBe(anchor.top - size.height - 6);
  });

  it("falls back below when above placement does not fit", () => {
    const low = { ...anchor, top: 20, bottom: 50 };
    const { top } = placeMenu(low, size, "start", "above");
    expect(top).toBe(low.bottom + 6);
  });
});
import { describe, expect, it } from "vitest";
import { providerBrand } from "./providerBrand";

describe("providerBrand", () => {
  it("uses Loom colors for known providers", () => {
    expect(providerBrand("openai", "OpenAI")).toEqual({ mark: "O", color: "#10a37f" });
  });

  it("falls back to initials and a stable color", () => {
    const a = providerBrand("custom", "Custom Co");
    const b = providerBrand("custom", "Custom Co");
    expect(a.mark).toBe("CU");
    expect(a.color).toBe(b.color);
  });
});
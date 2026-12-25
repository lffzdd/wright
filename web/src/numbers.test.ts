import { expect, it } from "vitest";
import { formatTokens } from "./numbers";

it.each([
  [0, "0"], [950, "950"], [1_000, "1K"], [1_521, "1.5K"], [18_240, "18.2K"], [99_960, "100K"], [128_000, "128K"],
  [999_600, "1M"], [1_048_576, "1.05M"], [24_930_000, "24.93M"],
])("writes %i tokens as %s", (tokens, text) => {
  expect(formatTokens(tokens)).toBe(text);
});

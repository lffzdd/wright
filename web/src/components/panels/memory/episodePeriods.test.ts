import { expect, it } from "vitest";
import { periodsOf } from "./episodePeriods";
import type { Episode } from "./types";

it("sorts episodes into days, weeks from Monday, and months", () => {
  const at = (...date: [number, number, number]) => (
    { id: date.join("-"), created_at: new Date(...date, 12).toISOString() } as Episode
  );
  // A Thursday.
  const now = new Date(2026, 11, 24, 18);
  const periods = periodsOf([
    at(2025, 11, 2), at(2026, 11, 24), at(2026, 11, 23), at(2026, 11, 21),
    at(2026, 11, 20), at(2026, 11, 14), at(2026, 11, 13), at(2026, 11, 1),
  ], now);
  expect(periods.map((period) => [period.key, period.items.length])).toEqual([
    ["today", 1], ["yesterday", 1], ["week", 1], ["last_week", 2], ["2026-11", 2], ["2025-11", 1],
  ]);
});

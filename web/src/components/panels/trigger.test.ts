import { describe, expect, it } from "vitest";
import { describeInterval, describeTrigger, readClock, splitInterval, toSeconds, writeClock } from "./trigger";

const tr = (key: string, params: Record<string, string | number> = {}) => `${key}${params.count === undefined ? "" : `:${params.count}`}`;

describe("schedule intervals", () => {
  it("picks the largest unit that divides the interval exactly", () => {
    expect(splitInterval(86400)).toEqual({ count: 1, unit: "days" });
    expect(splitInterval(7200)).toEqual({ count: 2, unit: "hours" });
    expect(splitInterval(5400)).toEqual({ count: 90, unit: "minutes" });
    expect(splitInterval(45)).toEqual({ count: 45, unit: "seconds" });
  });

  it("round-trips through seconds", () => {
    expect(toSeconds(3, "hours")).toBe(10800);
    expect(toSeconds(splitInterval(5400).count, splitInterval(5400).unit)).toBe(5400);
  });

  it("uses the singular phrase for one unit", () => {
    expect(describeInterval(3600, tr)).toBe("web.panel.every_one.hours");
    expect(describeInterval(1800, tr)).toBe("web.panel.every_many.minutes:30");
  });
});

describe("times of day", () => {
  it("reads back what it writes", () => {
    for (const clock of [{ time: "09:05", days: [1, 2, 3, 4, 5, 6, 0] }, { time: "23:00", days: [2, 0] }]) {
      expect(readClock(writeClock(clock))).toEqual(clock);
    }
    expect(writeClock({ time: "09:05", days: [2, 0] })).toBe("5 9 * * 0,2");
  });

  it("reads ranges and leaves what it cannot show alone", () => {
    expect(readClock("30 8 * * 1-5")).toEqual({ time: "08:30", days: [1, 2, 3, 4, 5] });
    expect(readClock("0 9 * * 5-7")?.days).toEqual([5, 6, 0]);
    for (const cron of ["*/5 * * * *", "0 9 1 * *", "0 9 * * 1/2", "0 9 * * MON"]) expect(readClock(cron)).toBeNull();
  });

  it("names the trigger", () => {
    expect(describeTrigger({ type: "cron", cron: "0 9 * * *" }, tr)).toBe("web.panel.clock_daily");
    expect(describeTrigger({ type: "cron", cron: "0 9 * * 1-5" }, tr)).toBe("web.panel.clock_workdays");
    expect(describeTrigger({ type: "cron", cron: "0 9 1 * *" }, tr)).toBe("web.panel.clock_monthly");
    expect(describeTrigger({ type: "cron", cron: "*/5 * * * *" }, tr)).toBe("cron */5 * * * *");
  });
});

import { afterEach, describe, expect, it } from "vitest";
import { setLocale, t } from "../../../i18n";
import { dayHeading } from "./labels";

afterEach(() => setLocale("en"));

describe("dayHeading", () => {
  it("writes the date in the language of the console, not of the browser", () => {
    const now = new Date(2026, 11, 28, 12);
    const day = new Date(2026, 11, 25, 9).toISOString();
    setLocale("zh-CN");
    expect(dayHeading(t, day, now)).toBe("12月25日周五");
    setLocale("en");
    expect(dayHeading(t, day, now)).toContain("December 25");
  });
});

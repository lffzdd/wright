import { afterEach, describe, expect, it } from "vitest";
import { setLocale, t } from "../../../i18n";
import { dayHeading, plainText } from "./labels";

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

describe("plainText", () => {
  it("drops the marks of Markdown and keeps the words", () => {
    expect(plainText("## Done\n\n- **Fixed** `app.py`, see [the notes](https://a.example)\n- kept `snake_case` and 2 * 3 * 4"))
      .toBe("Done Fixed app.py, see the notes kept snake_case and 2 * 3 * 4");
    expect(plainText("| File | State |\n|---|:--:|\n| a.py | ok |")).toBe("File，State a.py，ok");
  });
});

import { afterEach, expect, it } from "vitest";
import { setLocale } from "../../../i18n";
import { monthName } from "./monthName";

afterEach(() => { setLocale("en"); });

it("writes a month as the page's language does", () => {
  expect(monthName("2026-12")).toBe("December 2026");
  setLocale("zh-CN");
  expect(monthName("2026-12")).toBe("2026年12月");
});

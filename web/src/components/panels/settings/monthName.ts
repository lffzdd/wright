import { getLocale } from "../../../i18n";

/** `2026-12` the way the page's language writes a month. */
export function monthName(month: string): string {
  const [year, number] = month.split("-").map(Number);
  if (!year || !number) return month;
  return new Intl.DateTimeFormat(getLocale(), { year: "numeric", month: "long" }).format(new Date(year, number - 1, 1));
}

import { getLocale } from "../../../i18n";
import type { Episode } from "./types";

export type EpisodeFilter = "all" | "unfinished" | "lessons";
export type Period = {
  key: string;
  /** `today`, `yesterday`, `week` and `last_week` have a name of their own; a month is written from `at`. */
  kind: "today" | "yesterday" | "week" | "last_week" | "month";
  at: Date;
  items: Episode[];
};

export const unfinished = (episode: Episode) => episode.status !== "completed";

export function passes(episode: Episode, filter: EpisodeFilter): boolean {
  if (filter === "unfinished") return unfinished(episode);
  return filter === "all" || episode.lessons.length > 0;
}

const midnight = (date: Date, days = 0) => new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);

function kindOf(at: Date, now: Date): Period["kind"] {
  const monday = midnight(now, -((now.getDay() + 6) % 7));
  if (at >= midnight(now)) return "today";
  if (at >= midnight(now, -1)) return "yesterday";
  if (at >= monday) return "week";
  return at >= midnight(monday, -7) ? "last_week" : "month";
}

/** Episodes, newest first, as today, yesterday, this week, last week, and then month by month. */
export function periodsOf(episodes: Episode[], now = new Date()): Period[] {
  const periods = new Map<string, Period>();
  const dated = episodes.map((episode) => ({ episode, at: new Date(episode.created_at) }))
    .filter(({ at }) => !Number.isNaN(at.getTime()))
    .sort((a, b) => b.at.getTime() - a.at.getTime());
  for (const { episode, at } of dated) {
    const kind = kindOf(at, now);
    const key = kind === "month" ? `${at.getFullYear()}-${at.getMonth()}` : kind;
    const period = periods.get(key) ?? { key, kind, at, items: [] };
    period.items.push(episode);
    periods.set(key, period);
  }
  return [...periods.values()];
}

export function monthTitle(at: Date, now = new Date()): string {
  const locale = getLocale();
  if (at.getFullYear() !== now.getFullYear()) return at.toLocaleDateString(locale, { year: "numeric", month: "long" });
  // The long name of a month in Chinese is 十二月; dates here are written 12月.
  return at.toLocaleDateString(locale, { month: locale === "zh-CN" ? "short" : "long" });
}

/** The clock for a recent day, the weekday within two weeks, and the date before that. */
export function timeIn(kind: Period["kind"], iso: string): string {
  const at = new Date(iso);
  if (kind === "today" || kind === "yesterday") {
    return at.toLocaleTimeString(getLocale(), { hour: "2-digit", minute: "2-digit", hour12: false });
  }
  if (kind === "month") return at.toLocaleDateString(getLocale(), { month: "short", day: "numeric" });
  return at.toLocaleDateString(getLocale(), { weekday: "short" });
}

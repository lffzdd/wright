import { getLocale } from "../../i18n";

export type IntervalUnit = "seconds" | "minutes" | "hours" | "days";

export const INTERVAL_UNITS: IntervalUnit[] = ["minutes", "hours", "days", "seconds"];

const SECONDS: Record<IntervalUnit, number> = { seconds: 1, minutes: 60, hours: 3600, days: 86400 };

/** The largest unit that divides the interval exactly, so 7200 reads as 2 hours. */
export function splitInterval(seconds: number): { count: number; unit: IntervalUnit } {
  for (const unit of ["days", "hours", "minutes"] as const) {
    if (seconds >= SECONDS[unit] && seconds % SECONDS[unit] === 0) return { count: seconds / SECONDS[unit], unit };
  }
  return { count: seconds, unit: "seconds" };
}

export function toSeconds(count: number, unit: IntervalUnit): number {
  return count * SECONDS[unit];
}

export function describeInterval(
  seconds: number, tr: (key: string, params?: Record<string, string | number>) => string,
): string {
  const { count, unit } = splitInterval(seconds);
  return count === 1 ? tr(`web.panel.every_one.${unit}`) : tr(`web.panel.every_many.${unit}`, { count });
}

/** Cron weekday numbers in the order the form shows them; Sunday is 0. */
export const WEEKDAYS = [1, 2, 3, 4, 5, 6, 0];

export interface ClockTime { time: string; days: number[] }

export interface Trigger {
  type?: string; run_at?: number;
  every_seconds?: number; cron?: string; path?: string; url?: string; event_name?: string;
}

function weekdays(field: string): number[] | null {
  if (field === "*") return WEEKDAYS;
  const found = new Set<number>();
  for (const item of field.split(",")) {
    const range = /^([0-7])(?:-([0-7]))?$/.exec(item);
    if (!range) return null;
    for (let day = Number(range[1]); day <= Number(range[2] ?? range[1]); day += 1) found.add(day % 7);
  }
  return WEEKDAYS.filter((day) => found.has(day));
}

/** A cron expression that is one time on some weekdays; null for any other, which the form cannot show. */
export function readClock(cron: string): ClockTime | null {
  const parts = /^(\d{1,2}) (\d{1,2}) \* \* (\S+)$/.exec(cron);
  const days = parts && weekdays(parts[3]);
  if (!parts || !days?.length) return null;
  return { time: `${parts[2].padStart(2, "0")}:${parts[1].padStart(2, "0")}`, days };
}

export function writeClock({ time, days }: ClockTime): string {
  const [hour, minute] = time.split(":").map(Number);
  return `${minute} ${hour} * * ${days.length === 7 ? "*" : [...days].sort().join(",")}`;
}

/** "Today 15:00", "Tomorrow 15:00", else the date. */
export function describeMoment(
  seconds: number, tr: (key: string, params?: Record<string, string | number>) => string, now = new Date(),
): string {
  const date = new Date(seconds * 1000);
  const next = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  const time = date.toLocaleTimeString(getLocale(), { hour: "2-digit", minute: "2-digit" });
  if (date.toDateString() === now.toDateString()) return tr("web.panel.today_at", { time });
  if (date.toDateString() === next.toDateString()) return tr("web.panel.tomorrow_at", { time });
  const year = date.getFullYear() === now.getFullYear() ? undefined : "numeric";
  return date.toLocaleString(getLocale(), { year, month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function describeTrigger(
  trigger: Trigger | undefined, tr: (key: string, params?: Record<string, string | number>) => string,
): string {
  switch (trigger?.type) {
    case "interval": return describeInterval(trigger.every_seconds ?? 0, tr);
    case "once": return trigger.run_at ? describeMoment(trigger.run_at, tr) : tr("web.panel.trigger_once");
    case "file_change": return tr("web.panel.trigger_change", { what: trigger.path ?? "" });
    case "web_change": return tr("web.panel.trigger_change", { what: trigger.url ?? "" });
    case "event": return tr("web.panel.trigger_event", { name: trigger.event_name ?? "" });
    case "cron": {
      const clock = readClock(trigger.cron ?? "");
      const monthly = /^(\d{1,2} \d{1,2}) (\d{1,2}) \* \*$/.exec(trigger.cron ?? "");
      if (monthly) {
        const time = readClock(`${monthly[1]} * * *`)?.time ?? "";
        return tr("web.panel.clock_monthly", { day: monthly[2], time });
      }
      if (!clock) return `cron ${trigger.cron}`;
      if (clock.days.length === 7) return tr("web.panel.clock_daily", { time: clock.time });
      if (clock.days.join() === "1,2,3,4,5") return tr("web.panel.clock_workdays", { time: clock.time });
      const days = clock.days.map((day) => tr(`web.panel.weekday.${day}`)).join(tr("web.panel.weekday_separator"));
      return tr("web.panel.clock_days", { days, time: clock.time });
    }
    default: return tr("web.panel.trigger_other", { type: trigger?.type ?? "?" });
  }
}

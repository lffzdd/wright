import { INTERVAL_UNITS, WEEKDAYS, readClock, splitInterval, toSeconds, writeClock, type IntervalUnit, type Trigger } from "./trigger";
import { Segmented } from "./capability";
import { Select } from "../ui/Select";
import { useT } from "../../i18n";

/** What the form holds while it is edited; the inputs may be incomplete. */
export interface When { mode: "interval" | "clock"; count: string; unit: IntervalUnit; time: string; days: number[] }

const FRESH: When = { mode: "interval", count: "1", unit: "hours", time: "09:00", days: WEEKDAYS };

/** Null for a trigger this form does not know. */
export function whenOf(trigger: Trigger | undefined): When | null {
  if (!trigger) return FRESH;
  if (trigger.type === "interval") {
    const { count, unit } = splitInterval(trigger.every_seconds ?? 3600);
    return { ...FRESH, count: String(count), unit };
  }
  const clock = trigger.type === "cron" ? readClock(trigger.cron ?? "") : null;
  return clock && { ...FRESH, mode: "clock", ...clock };
}

/** Null while something is missing. */
export function triggerOf(when: When): Trigger | null {
  if (when.mode === "clock") return when.time && when.days.length ? { type: "cron", cron: writeClock(when) } : null;
  const amount = Number(when.count);
  return Number.isFinite(amount) && amount > 0 ? { type: "interval", every_seconds: toSeconds(amount, when.unit) } : null;
}

export function WhenField({ value, onChange }: { value: When; onChange: (next: When) => void }) {
  const tr = useT();
  const toggle = (day: number) => onChange({
    ...value, days: WEEKDAYS.filter((item) => (item === day) !== value.days.includes(item)),
  });
  return <div className="dialog-field"><span>{tr("web.panel.when")}</span>
    <Segmented label={tr("web.panel.when")} value={value.mode} onChange={(mode) => onChange({ ...value, mode })}
      options={[{ value: "interval", label: tr("web.panel.when_interval") }, { value: "clock", label: tr("web.panel.when_clock") }]} />
    {value.mode === "interval" ? <div className="interval-field"><span aria-hidden="true">{tr("web.panel.every")}</span>
      <input aria-label={tr("web.panel.run_every")} type="number" min={1} value={value.count}
        onChange={(event) => onChange({ ...value, count: event.target.value })} />
      <Select className="field-select" ariaLabel={tr("web.panel.interval_unit")} value={value.unit}
        onChange={(unit) => onChange({ ...value, unit: unit as IntervalUnit })}
        options={INTERVAL_UNITS.map((unit) => ({ value: unit, label: tr(`web.panel.unit.${unit}`) }))} />
    </div> : <div className="clock-field">
      <input aria-label={tr("web.panel.clock_time")} type="time" value={value.time}
        onChange={(event) => onChange({ ...value, time: event.target.value })} />
      <div className="weekday-field" role="group" aria-label={tr("web.panel.clock_weekdays")}>
        {WEEKDAYS.map((day) => <button key={day} type="button" className="button" aria-pressed={value.days.includes(day)}
          onClick={() => toggle(day)}>{tr(`web.panel.weekday.${day}`)}</button>)}
      </div>
    </div>}
  </div>;
}

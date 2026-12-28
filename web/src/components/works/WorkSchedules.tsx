import { useCallback, useEffect, useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { ScheduleForm, workOfSchedule } from "../panels/ScheduleForm";
import { describeTrigger, type Trigger } from "../panels/trigger";
import { Icon } from "../ui/Icon";
import { Switch } from "../panels/capability";

type Row = Record<string, unknown>;

/** When a work begins by itself in this project. */
export function WorkSchedules({ work, projectId, onError }: {
  work: Work; projectId: string | null; onError: (error: unknown) => void;
}) {
  const tr = useT();
  const [rows, setRows] = useState<Row[]>([]);
  /** The one in the form; null for a new one. */
  const [form, setForm] = useState<Row | null>();
  const load = useCallback(async () => {
    const all = projectId ? await api.projectSchedules(projectId) : [];
    setRows((Array.isArray(all) ? all : []).filter((row) => workOfSchedule(row) === work.id));
  }, [projectId, work.id]);
  useEffect(() => { load().catch(() => undefined); }, [load]);
  if (!projectId) return null;
  const toggle = (row: Row, on: boolean) => {
    api.scheduleAction(projectId, String(row.id), on ? "resume" : "pause").then(load).catch(onError);
  };
  return <section className="work-schedules">
    <h2 className="blocks-loose">{tr("web.work.schedules")}</h2>
    <p className="hint">{tr("web.work.schedules_help")}</p>
    {rows.map((row) => <div key={String(row.id)} className="work-schedule">
      <button type="button" className="work-schedule-open" onClick={() => setForm(row)}>
        <Icon name="clock" size={14} /><b>{String(row.name)}</b>
        <span>{describeTrigger(row.trigger as Trigger | undefined, tr)}</span>
      </button>
      <Switch label={tr("web.panel.toggle_schedule", { name: String(row.name) })} checked={row.status === "active"}
        disabled={row.status !== "active" && row.status !== "paused"} onChange={(on) => toggle(row, on)} />
    </div>)}
    {form === undefined
      ? <button type="button" className="text-button work-add" onClick={() => setForm(null)}>
        <Icon name="plus" size={13} />{tr("web.work.schedule_add")}</button>
      : <ScheduleForm key={String(form?.id ?? "new")} projectId={projectId} row={form ?? undefined}
        work={work.id} onSaved={async () => { await load(); setForm(undefined); }}
        onClose={() => setForm(undefined)} onError={onError} />}
  </section>;
}

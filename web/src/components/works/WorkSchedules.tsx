import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { isGoing, RunList, type ScheduleRun } from "../panels/RunList";
import { ScheduleForm, actionOf, workOfSchedule, type ScheduleStart } from "../panels/ScheduleForm";
import { describeTrigger, type Trigger } from "../panels/trigger";
import { confirmDialog } from "../ui/dialogs";
import { Icon } from "../ui/Icon";
import { MenuButton, type MenuEntry } from "../ui/Menu";
import { Switch } from "../panels/capability";

type Row = Record<string, unknown>;

const POLL_MS = 2_000;

/** When a work begins by itself in this project. */
export function WorkSchedules({ work, projectId, adding, openSession, onError }: {
  /** Begins with the form for a new one, in view. */
  adding?: ScheduleStart;
  work: Work; projectId: string | null; openSession: (sessionId: string) => Promise<void>;
  onError: (error: unknown) => void;
}) {
  const tr = useT();
  const [rows, setRows] = useState<Row[]>([]);
  /** The one in the form; null for a new one. */
  const [form, setForm] = useState<Row | null | undefined>(adding ? null : undefined);
  const section = useRef<HTMLElement>(null);
  const asked = Boolean(adding);
  useEffect(() => { if (asked) section.current?.scrollIntoView?.({ block: "center" }); }, [asked]);
  const load = useCallback(async () => {
    const all = projectId ? await api.projectSchedules(projectId) : [];
    setRows((Array.isArray(all) ? all : []).filter((row) => actionOf(row) === "new" && workOfSchedule(row) === work.id));
  }, [projectId, work.id]);
  useEffect(() => { load().catch(() => undefined); }, [load]);
  const { history, show, hide } = useRuns(projectId, onError);
  if (!projectId) return null;
  const act = (row: Row, action: string, body?: Row) => api.scheduleAction(projectId, String(row.id), action, body);
  const toggle = (row: Row, on: boolean) => { act(row, on ? "resume" : "pause").then(load).catch(onError); };
  const remove = async (row: Row) => {
    const title = tr("web.panel.delete_schedule_confirm", { name: String(row.name) });
    if (!await confirmDialog({ title, danger: true })) return;
    setForm(undefined);
    await act(row, "delete", { confirm: true }).then(load).catch(onError);
  };
  const openRun = (id: string) => { openSession(id).catch(onError); };
  const menu = (row: Row): MenuEntry[] => {
    const id = String(row.id);
    const shown = history?.id === id;
    return [
      { label: tr("web.panel.run_now"), onSelect: () => { act(row, "run").then(() => show(id)).catch(onError); } },
      { label: tr("web.panel.edit"), onSelect: () => setForm(row) },
      { label: tr(shown ? "web.panel.hide_history" : "web.panel.history"), onSelect: () => (shown ? hide() : show(id)) },
      "separator",
      { label: tr("web.panel.delete"), danger: true, onSelect: () => { void remove(row); } },
    ];
  };
  return <section ref={section} className="work-schedules">
    <h2 className="blocks-loose">{tr("web.work.schedules")}</h2>
    <p className="hint">{tr("web.work.schedules_help")}</p>
    {rows.map((row) => <Fragment key={String(row.id)}><div className="work-schedule">
      <button type="button" className="work-schedule-open" onClick={() => setForm(row)}>
        <Icon name="clock" size={14} /><b>{String(row.name)}</b>
        <span>{describeTrigger(row.trigger as Trigger | undefined, tr)}</span>
      </button>
      <Switch label={tr("web.panel.toggle_schedule", { name: String(row.name) })} checked={row.status === "active"}
        disabled={row.status !== "active" && row.status !== "paused"} onChange={(on) => toggle(row, on)} />
      <MenuButton label={tr("web.work.schedule_more", { name: String(row.name) })} items={menu(row)}>
        <Icon name="dots" size={16} /></MenuButton>
    </div>
    {history && history.id === row.id && <RunList runs={history.runs} onOpen={openRun} />}</Fragment>)}
    {form === undefined
      ? <button type="button" className="text-button work-add" onClick={() => setForm(null)}>
        <Icon name="plus" size={13} />{tr("web.work.schedule_add")}</button>
      : <ScheduleForm key={String(form?.id ?? "new")} projectId={projectId} row={form ?? undefined} start={adding}
        work={work.id} onSaved={async () => { await load(); setForm(undefined); }}
        onClose={() => setForm(undefined)} onError={onError} />}
  </section>;
}

/** The runs of one schedule, followed while one of them goes on. */
function useRuns(projectId: string | null, onError: (error: unknown) => void) {
  const [history, setHistory] = useState<{ id: string; runs: ScheduleRun[] } | null>(null);
  const show = (id: string) => {
    if (projectId) api.scheduleRuns(projectId, id).then((runs) => setHistory({ id, runs })).catch(onError);
  };
  useEffect(() => {
    if (!projectId || !history?.runs.some(isGoing)) return undefined;
    const { id } = history;
    let live = true;
    const timer = window.setTimeout(() => {
      // A new object each time, so that one that failed to load is asked for again.
      api.scheduleRuns(projectId, id).then((runs) => ({ id, runs }), () => ({ ...history }))
        .then((next) => { if (live) setHistory(next); });
    }, POLL_MS);
    return () => { live = false; window.clearTimeout(timer); };
  }, [history, projectId]);
  return { history, show, hide: () => setHistory(null) };
}

import { useEffect, useEffectEvent, useRef, useState } from "react";
import { Clock, Plus } from "@phosphor-icons/react";
import { confirmDialog } from "../ui/dialogs";
import { shortTime } from "../inspector/Inspector";
import { CapabilityPage, EmptyState, Row, Switch, Tag } from "./capability";
import { describeTrigger, type Trigger } from "./trigger";
import { ScheduleForm, workOfSchedule } from "./ScheduleForm";
import { WorkIcon } from "../works/WorkIcon";
import { DEFAULT_WORK } from "../../app/useWorks";
import type { Work } from "../../types";
import { PageNotice, noteOf, preview, stamp, type Notice } from "./shared";
import { api } from "../../api";
import { useT } from "../../i18n";


function runTone(status: string): "ok" | "danger" | "accent" | "neutral" {
  if (status === "completed") return "ok";
  if (status === "failed") return "danger";
  if (status === "running" || status === "dispatched" || status === "queued" || status === "waiting_retry") return "accent";
  return "neutral";
}

const REFRESH_MS = 5_000;

export function SchedulesPage({ projectId, works, openSession, onChanged }: {
  projectId: string | null;
  works?: Work[];
  openSession: (sessionId: string) => Promise<void>;
  onChanged?: () => void;
}) {
  const tr = useT();
  const [rows, setRows] = useState<Array<Record<string, unknown>>>([]);
  const [history, setHistory] = useState<{ id: string; runs: Array<Record<string, unknown>> } | null>(null);
  const [notice, setNotice] = useState<Notice>({ tone: "idle", text: "" });
  /** The schedule in the form; null for a new one. */
  const [form, setForm] = useState<Record<string, unknown> | null>();
  const [busy, setBusy] = useState(false);
  const generation = useRef(0);
  const load = async () => {
    const request = ++generation.current;
    if (!projectId) { setNotice({ tone: "idle", text: "" }); return; }
    setNotice({ tone: "busy", text: tr("web.panel.loading") });
    try {
      const next = await api.projectSchedules(projectId);
      if (request !== generation.current) return;
      setRows(next);
      setNotice({ tone: "idle", text: "" });
    } catch (error) {
      if (request === generation.current) setNotice(noteOf(error));
    }
  };
  const loadProject = useEffectEvent(() => load());
  useEffect(() => {
    generation.current += 1;
    setRows([]); setHistory(null); setForm(undefined); setBusy(false);
    loadProject().catch(() => undefined);
  }, [projectId]);
  // Runs start and end by themselves, so the page follows them while it is open.
  const follow = useEffectEvent(async () => {
    if (!projectId || document.hidden) return;
    const request = generation.current;
    const open = history?.id;
    const [latest, runs] = await Promise.all([
      api.projectSchedules(projectId), open ? api.scheduleRuns(projectId, open) : [],
    ]);
    if (request !== generation.current) return;
    setRows(latest);
    if (open) setHistory((shown) => shown?.id === open ? { id: open, runs } : shown);
  });
  useEffect(() => {
    let live = true;
    const timer = window.setInterval(() => { if (live) follow().catch(() => undefined); }, REFRESH_MS);
    return () => { live = false; window.clearInterval(timer); };
  }, [projectId]);
  const act = async (id: string, action: string, title = id) => {
    if (!projectId || busy) return;
    if (action === "delete" && !await confirmDialog({ title: tr("web.panel.delete_schedule_confirm", { name: title }), danger: true })) return;
    setBusy(true);
    setNotice({ tone: "busy", text: tr("web.saving") });
    try { await api.scheduleAction(projectId, id, action, action === "delete" ? { confirm: true } : {}); await load(); onChanged?.(); }
    catch (error) { setNotice(noteOf(error)); }
    finally { setBusy(false); }
  };
  const showHistory = async (id: string) => {
    if (history?.id === id) { setHistory(null); return; }
    if (!projectId) return;
    const request = generation.current;
    try {
      const runs = await api.scheduleRuns(projectId, id);
      if (request === generation.current) setHistory({ id, runs });
    } catch (error) { setNotice(noteOf(error)); }
  };
  const runNow = async (id: string) => {
    if (!projectId || busy) return;
    setBusy(true);
    setNotice({ tone: "busy", text: tr("web.saving") });
    try {
      await api.scheduleAction(projectId, id, "run");
      // The history shows the run from waiting to its answer.
      const runs = await api.scheduleRuns(projectId, id);
      await load();
      setHistory({ id, runs });
    } catch (error) { setNotice(noteOf(error)); }
    finally { setBusy(false); }
  };
  const openRun = async (id: string) => {
    if (!projectId) return;
    try { await openSession((await api.openRun(projectId, id)).session_id); }
    catch (error) { setNotice(noteOf(error)); }
  };
  return <CapabilityPage id="schedule-title" title={tr("web.panel.schedules")}
    subtitle={tr("web.panel.schedules_help")}
    actions={projectId && form === undefined ? <button type="button" className="button primary" onClick={() => setForm(null)}><Plus size={12} weight="bold" />{tr("web.panel.new_schedule")}</button> : undefined}
    notice={<PageNotice notice={notice} />}>
    {!projectId ? <EmptyState icon={<Clock size={22} />} title={tr("web.panel.no_project")} /> : <div className="cap-stack">
      {form !== undefined && <ScheduleForm key={String(form?.id ?? "new")} projectId={projectId} row={form ?? undefined}
        works={works} onSaved={async () => { setForm(undefined); await load(); onChanged?.(); }}
        onClose={() => setForm(undefined)} onError={(error) => setNotice(noteOf(error))} />}
      {rows.length ? <ul className="cap-list">{rows.map((row) => {
        const id = String(row.id);
        const title = String(row.name ?? row.id);
        const status = String(row.status ?? "");
        const next = stamp(row.next_run_at);
        const doneBy = workOfSchedule(row);
        const work = doneBy === DEFAULT_WORK ? undefined : works?.find((item) => item.id === doneBy);
        const toggleable = status === "active" || status === "paused";
        return <Row key={id} title={title} preview={preview(row.prompt)}
          meta={<>
            {work && <span className="schedule-work"><WorkIcon work={work} />{work.name}</span>}
            <Tag>{describeTrigger(row.trigger as Trigger | undefined, tr)}</Tag>
            {status && status !== "active" && <Tag tone={status === "paused" ? "warning" : "neutral"}>{tr(`web.panel.schedule_status.${status}`)}</Tag>}
            {next && status === "active" && <span className="cap-row-time">{tr("web.panel.next_run", { time: shortTime(next) })}</span>}
          </>}
          side={<Switch label={tr("web.panel.toggle_schedule", { name: title })} checked={status === "active"} disabled={!toggleable || busy} onChange={(on) => { act(id, on ? "resume" : "pause").catch(() => undefined); }} />}
          menu={[
            { label: tr("web.panel.run_now"), disabled: busy, onSelect: () => { runNow(id).catch(() => undefined); } },
            { label: tr("web.panel.edit"), disabled: busy, onSelect: () => setForm(row) },
            { label: tr(history?.id === id ? "web.panel.hide_history" : "web.panel.history"), onSelect: () => { showHistory(id).catch(() => undefined); } },
            "separator",
            { label: tr("web.panel.delete"), danger: true, disabled: busy, onSelect: () => { act(id, "delete", title).catch(() => undefined); } },
          ]}>
          {history?.id === id && <ul className="run-list" aria-label={tr("web.panel.history")}>
            {history.runs.length ? history.runs.map((run) => {
              const runStatus = String(run.status ?? "");
              const at = stamp(run.started_at) ?? stamp(run.created_at);
              const outcome = String(run.result || run.error || "");
              return <li key={String(run.id ?? run.run_id)}>
                <Tag tone={runTone(runStatus)}>{tr(`web.panel.run_status.${runStatus}`)}</Tag>
                {at && <span className="cap-row-time">{shortTime(at)}</span>}
                {Boolean(run.openable) && <button type="button" className="button run-open"
                  onClick={() => { openRun(String(run.id)).catch(() => undefined); }}>{tr("web.panel.open_run")}</button>}
                {outcome && <p className="run-outcome">{outcome}</p>}
              </li>;
            }) : <li className="empty-small">{tr("web.panel.no_runs")}</li>}
          </ul>}
        </Row>;
      })}</ul> : form === undefined && notice.tone !== "busy" && <EmptyState icon={<Clock size={22} />} title={tr("web.panel.no_schedules")}>{tr("web.panel.schedules_hint")}</EmptyState>}
    </div>}
  </CapabilityPage>;
}

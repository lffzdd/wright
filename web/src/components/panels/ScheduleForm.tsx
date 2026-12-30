import { useState } from "react";
import { api } from "../../api";
import { DEFAULT_WORK } from "../../app/useWorkEditor";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { isImeComposing } from "../ui/keyboard";
import { Select } from "../ui/Select";
import { WorkIcon } from "../works/WorkIcon";
import { Segmented } from "./capability";
import { Field } from "./shared";
import type { Trigger } from "./trigger";
import { triggerOf, WhenField, whenOf, type When } from "./WhenField";

/** What happens when it is due: a reminder, more of the conversation it was made in, or a new one. */
export type ScheduleAction = "notify" | "here" | "new";

export function actionOf(row: Record<string, unknown> | undefined): ScheduleAction {
  return row?.action === "notify" || row?.action === "here" ? row.action : "new";
}

/** The id of the work that does a schedule. */
export function workOfSchedule(row: Record<string, unknown>): string {
  const config = row.run_config as { work?: string } | undefined;
  return config?.work || DEFAULT_WORK;
}

export type ScheduleStart = { name: string; prompt: string; trigger?: Trigger };

/** Makes a schedule, or changes `row`. */
export function ScheduleForm({ projectId, row, start, work, works = [], onSaved, onClose, onError }: {
  projectId: string; row?: Record<string, unknown>;
  /** What a new one begins with. */
  start?: ScheduleStart;
  /** The work it begins with. */
  work?: string;
  /** What can be chosen; without any it is not asked. */
  works?: Work[];
  onSaved: () => Promise<void>; onClose: () => void; onError: (error: unknown) => void;
}) {
  const tr = useT();
  const [name, setName] = useState(String(row?.name ?? start?.name ?? ""));
  const [prompt, setPrompt] = useState(String(row?.prompt ?? start?.prompt ?? ""));
  // Null for a trigger the form does not know; it is left as it is.
  const [first] = useState(() => whenOf((row?.trigger ?? start?.trigger) as Trigger | undefined));
  const [when, setWhen] = useState<When | null>(first);
  const [action, setAction] = useState(actionOf(row));
  const [doneBy, setDoneBy] = useState(row ? workOfSchedule(row) : work ?? DEFAULT_WORK);
  const [busy, setBusy] = useState(false);
  const reminder = action === "notify";
  // Only a conversation can say that it wants to be gone on with.
  const actions: ScheduleAction[] = actionOf(row) === "here" ? ["notify", "here", "new"] : ["notify", "new"];
  const choose = (next: ScheduleAction) => {
    setAction(next);
    // Most reminders are for one moment; a time someone already set stays.
    if (first && when && !row && (when === first || when.moment === first.moment)) {
      setWhen(next === "notify" ? { ...when, mode: "once" } : first);
    }
  };
  const chosen = works.find(({ id }) => id === doneBy);
  const save = async () => {
    const trigger = when && triggerOf(when);
    if ((!reminder && !name.trim()) || !prompt.trim() || (when && !trigger)) {
      onError(new Error(tr("web.panel.schedule_required")));
      return;
    }
    const before = (row?.trigger as Trigger | undefined)?.run_at;
    if (trigger?.run_at && trigger.run_at !== before && trigger.run_at * 1000 < Date.now()) {
      onError(new Error(tr("web.panel.when_past")));
      return;
    }
    const named = action === "new" && (works.length || work) ? { work: doneBy === DEFAULT_WORK ? "" : doneBy } : {};
    const title = reminder ? prompt.trim().split("\n")[0].slice(0, 60) : name;
    const done = row && action === actionOf(row) ? {} : { action };
    const values = { name: title, prompt, ...done, ...named, ...(trigger ? { trigger } : {}) };
    setBusy(true);
    try {
      if (row) await api.scheduleAction(projectId, String(row.id), "update", values);
      else await api.createSchedule(projectId, { ...values, recovery_policy: "manual" });
      await onSaved();
    } catch (error) { onError(error); }
    finally { setBusy(false); }
  };
  return <div className="cap-form" onKeyDown={(event) => {
    if (isImeComposing(event) || event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    onClose();
  }}>
    <h3>{tr(row ? "web.panel.edit_schedule" : "web.panel.add_schedule")}</h3>
    {!work && <div className="dialog-field"><span>{tr("web.panel.action")}</span>
      <Segmented label={tr("web.panel.action")} value={action} onChange={choose}
        options={actions.map((value) => ({ value, label: tr(`web.panel.action.${value}`) }))} />
    </div>}
    {!reminder && <Field label={tr("web.panel.name")}><input value={name} onChange={(event) => setName(event.target.value)} autoFocus
      placeholder={tr("web.panel.schedule_name_example")} /></Field>}
    {action === "new" && works.length > 0 && <div className="dialog-field"><span>{tr("web.panel.schedule_work")}</span>
      <Select className="field-select" ariaLabel={tr("web.panel.schedule_work")} value={doneBy} onChange={setDoneBy}
        leading={chosen && <WorkIcon work={chosen} />}
        options={[...works.map(({ id, name: label }) => ({ value: id, label })),
          ...(chosen ? [] : [{ value: doneBy, label: tr("web.panel.schedule_work_gone") }])]} />
    </div>}
    <Field label={tr(reminder ? "web.panel.reminder" : "web.panel.prompt")}><textarea value={prompt} onChange={(event) => setPrompt(event.target.value)} rows={reminder ? 2 : 4}
      placeholder={tr(reminder ? "web.panel.reminder_example" : "web.panel.schedule_prompt_example")} /></Field>
    {when && <WhenField value={when} onChange={setWhen} />}
    <div className="dialog-actions">
      <button type="button" className="button" disabled={busy} onClick={onClose}>{tr("web.cancel")}</button>
      <button type="button" className="button primary" disabled={busy} onClick={() => { void save(); }}>
        {tr(row ? "web.panel.save_schedule" : "web.panel.create_schedule")}</button>
    </div>
  </div>;
}

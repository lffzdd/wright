import { useState } from "react";
import { api } from "../../api";
import { DEFAULT_WORK } from "../../app/useWorks";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { isImeComposing } from "../ui/keyboard";
import { Select } from "../ui/Select";
import { WorkIcon } from "../works/WorkIcon";
import { Field } from "./shared";
import type { Trigger } from "./trigger";
import { triggerOf, WhenField, whenOf } from "./WhenField";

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
  const [when, setWhen] = useState(whenOf((row?.trigger ?? start?.trigger) as Trigger | undefined));
  const [doneBy, setDoneBy] = useState(row ? workOfSchedule(row) : work ?? DEFAULT_WORK);
  const [busy, setBusy] = useState(false);
  const chosen = works.find(({ id }) => id === doneBy);
  const save = async () => {
    const trigger = when && triggerOf(when);
    if (!name.trim() || !prompt.trim() || (when && !trigger)) {
      onError(new Error(tr("web.panel.schedule_required")));
      return;
    }
    const named = works.length || work ? { work: doneBy === DEFAULT_WORK ? "" : doneBy } : {};
    const values = { name, prompt, ...named, ...(trigger ? { trigger } : {}) };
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
    <Field label={tr("web.panel.name")}><input value={name} onChange={(event) => setName(event.target.value)} autoFocus
      placeholder={tr("web.panel.schedule_name_example")} /></Field>
    {works.length > 0 && <div className="dialog-field"><span>{tr("web.panel.schedule_work")}</span>
      <Select className="field-select" ariaLabel={tr("web.panel.schedule_work")} value={doneBy} onChange={setDoneBy}
        leading={chosen && <WorkIcon work={chosen} />}
        options={[...works.map(({ id, name: label }) => ({ value: id, label })),
          ...(chosen ? [] : [{ value: doneBy, label: tr("web.panel.schedule_work_gone") }])]} />
    </div>}
    <Field label={tr("web.panel.prompt")}><textarea value={prompt} onChange={(event) => setPrompt(event.target.value)} rows={4}
      placeholder={tr("web.panel.schedule_prompt_example")} /></Field>
    {when && <WhenField value={when} onChange={setWhen} />}
    <div className="dialog-actions">
      <button type="button" className="button" disabled={busy} onClick={onClose}>{tr("web.cancel")}</button>
      <button type="button" className="button primary" disabled={busy} onClick={() => { void save(); }}>
        {tr(row ? "web.panel.save_schedule" : "web.panel.create_schedule")}</button>
    </div>
  </div>;
}

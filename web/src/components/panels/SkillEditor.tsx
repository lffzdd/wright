import { useState, type KeyboardEvent } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { SkillFileView } from "../../types";
import { confirmDialog } from "../ui/dialogs";
import { isImeComposing } from "../ui/keyboard";
import { Segmented, Tag } from "./capability";
import { Field, noteOf, PageNotice, type Notice } from "./shared";

const QUIET: Notice = { tone: "idle", text: "" };
type Editable = "project" | "user";

/** What a skill consists of when it is new: its name, when to use it and what to do. */
export function NewSkill({ projectId, onSaved, onCancel }: {
  projectId: string; onSaved: () => void; onCancel: () => void;
}) {
  const tr = useT();
  const [id, setId] = useState("");
  const [description, setDescription] = useState("");
  const [body, setBody] = useState("");
  const [scope, setScope] = useState<Editable>("project");
  const [notice, setNotice] = useState(QUIET);
  const save = async () => {
    if (!id.trim() || !description.trim() || !body.trim()) {
      setNotice({ tone: "error", text: tr("web.panel.skill_required") });
      return;
    }
    setNotice({ tone: "busy", text: tr("web.saving") });
    try {
      await api.saveSkillFile(projectId, id.trim(), { scope, description, body });
      onSaved();
    } catch (error) { setNotice(noteOf(error)); }
  };
  const onKeyDown = (event: KeyboardEvent) => {
    if (isImeComposing(event) || event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    onCancel();
  };
  return <div className="cap-form" onKeyDown={onKeyDown}>
    <h3>{tr("web.panel.add_skill")}</h3>
    <PageNotice notice={notice} />
    <Field label={tr("web.panel.skill_id")}>
      <input value={id} onChange={(event) => setId(event.target.value)} placeholder="release-notes" autoFocus />
    </Field>
    <Field label={tr("web.panel.skill_when")}>
      <input value={description} onChange={(event) => setDescription(event.target.value)}
        placeholder={tr("web.panel.skill_when_example")} />
    </Field>
    <Field label={tr("web.panel.skill_body")}>
      <textarea className="mono" value={body} onChange={(event) => setBody(event.target.value)} rows={8}
        placeholder={tr("web.panel.skill_body_example")} />
    </Field>
    <div className="dialog-field"><span>{tr("web.panel.scope")}</span>
      <Segmented label={tr("web.panel.scope")} value={scope} onChange={setScope} options={[
        { value: "project", label: tr("web.panel.scope_project") }, { value: "user", label: tr("web.panel.scope_user") },
      ]} /></div>
    <div className="dialog-actions">
      <button type="button" className="button" onClick={onCancel}>{tr("web.cancel")}</button>
      <button type="button" className="button primary" disabled={notice.tone === "busy"}
        onClick={() => { save().catch(() => undefined); }}>{tr("web.panel.save_skill")}</button>
    </div>
  </div>;
}

/** The SKILL.md of one skill. Wright's own and those of plugins can be read, and Wright's own copied. */
export function SkillEditor({ projectId, skill, onSaved, onClose }: {
  projectId: string; skill: SkillFileView;
  /** With the skill as it is on disk now. */
  onSaved: (skill: SkillFileView) => void;
  onClose: () => void;
}) {
  const tr = useT();
  const [text, setText] = useState(skill.text);
  const [notice, setNotice] = useState(QUIET);
  const editable = skill.scope === "project" || skill.scope === "user";
  const changed = text !== skill.text;
  const write = async (scope: string, expected_revision?: string) => {
    setNotice({ tone: "busy", text: tr("web.saving") });
    try {
      onSaved(await api.saveSkillFile(projectId, skill.id, { scope, text, expected_revision }));
      setNotice(QUIET);
    } catch (error) { setNotice(noteOf(error)); }
  };
  const close = async () => {
    if (changed && !await confirmDialog({ title: tr("web.panel.skill_discard", { name: skill.id }), danger: true })) return;
    onClose();
  };
  const more = skill.file_count - skill.files.length;
  const onKeyDown = (event: KeyboardEvent) => {
    if (isImeComposing(event) || event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    close().catch(() => undefined);
  };
  return <div className="cap-form" onKeyDown={onKeyDown}>
    <div className="skill-editor-head"><h3>{skill.id}</h3>
      <Tag tone="accent">{tr(`web.panel.scope_tag_${skill.scope}`)}</Tag></div>
    <span className="skill-path">{skill.path}</span>
    {!editable && <p className="hint">{tr(`web.panel.skill_readonly_${skill.scope}`)}</p>}
    <PageNotice notice={notice} />
    <textarea className="mono skill-text" aria-label={tr("web.panel.skill_file", { name: skill.id })} value={text}
      readOnly={!editable} spellCheck={false} onChange={(event) => setText(event.target.value)} />
    {skill.files.length > 0 && <p className="skill-path">{tr("web.panel.skill_files")} {skill.files.join(" · ")}
      {more > 0 && ` · +${more}`}</p>}
    <div className="dialog-actions">
      <button type="button" className="button" onClick={() => { close().catch(() => undefined); }}>
        {tr(changed ? "web.cancel" : "web.panel.back")}</button>
      {editable && <button type="button" className="button primary" disabled={!changed || notice.tone === "busy"}
        onClick={() => { write(skill.scope, skill.revision).catch(() => undefined); }}>{tr("web.panel.save_skill")}</button>}
      {skill.scope === "builtin" && <button type="button" className="button primary" disabled={notice.tone === "busy"}
        onClick={() => { write("user").catch(() => undefined); }}>{tr("web.panel.skill_customize")}</button>}
    </div>
  </div>;
}

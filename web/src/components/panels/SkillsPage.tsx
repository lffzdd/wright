import { useEffect, useEffectEvent, useState } from "react";
import { Plus, PuzzlePiece } from "@phosphor-icons/react";
import { confirmDialog } from "../ui/dialogs";
import { CapabilityPage, EmptyState, Row, Segmented, Tag } from "./capability";
import { Field, PageNotice, noteOf, preview, type Notice } from "./shared";
import { api } from "../../api";
import { useT } from "../../i18n";

export function SkillsPage({ projectId }: { projectId: string | null }) {
  const tr = useT();
  const [skills, setSkills] = useState<Array<Record<string, unknown>>>([]);
  const [notice, setNotice] = useState<Notice>({ tone: "idle", text: "" });
  const [creating, setCreating] = useState(false);
  const [skillId, setSkillId] = useState("");
  const [description, setDescription] = useState("");
  const [body, setBody] = useState("");
  const [scope, setScope] = useState<"project" | "user">("project");
  const load = async () => {
    if (!projectId) return;
    setNotice({ tone: "busy", text: tr("web.panel.loading") });
    try {
      const result = await api.skillFiles(projectId);
      setSkills(result.skills);
      setNotice({ tone: "idle", text: "" });
    } catch (error) { setNotice(noteOf(error)); }
  };
  const loadProject = useEffectEvent(() => load());
  useEffect(() => { setSkills([]); setCreating(false); loadProject().catch(() => undefined); }, [projectId]);
  const save = async () => {
    if (!projectId || !skillId.trim() || !body.trim()) { setNotice({ tone: "error", text: tr("web.panel.skill_required") }); return; }
    if (!await confirmDialog({ title: tr("web.panel.save_skill_confirm", { name: skillId, scope }) })) return;
    setNotice({ tone: "busy", text: tr("web.saving") });
    try { await api.saveSkillFile(projectId, skillId.trim(), { scope, description, body, confirm: true }); setSkillId(""); setDescription(""); setBody(""); setCreating(false); await load(); }
    catch (error) { setNotice(noteOf(error)); }
  };
  const remove = async (skill: Record<string, unknown>) => {
    if (!projectId || !await confirmDialog({ title: tr("web.panel.delete_skill_confirm", { name: String(skill.id), scope: String(skill.scope ?? "project") }), danger: true })) return;
    try { await api.deleteSkillFile(projectId, String(skill.id), String(skill.scope ?? "project")); await load(); }
    catch (error) { setNotice(noteOf(error)); }
  };
  const newButton = <button type="button" className="button primary" onClick={() => setCreating(true)}><Plus size={12} weight="bold" />{tr("web.panel.new_skill")}</button>;
  return <CapabilityPage id="skills-title" title={tr("web.panel.skills")} subtitle={projectId ? tr("web.panel.skills_hint") : undefined}
    actions={projectId && !creating ? newButton : undefined} notice={<PageNotice notice={notice} />}>
    {!projectId ? <EmptyState icon={<PuzzlePiece size={22} />} title={tr("web.panel.no_project")}>{tr("web.panel.needs_workspace")}</EmptyState> : <div className="cap-stack">
      {creating && <div className="cap-form">
        <h3>{tr("web.panel.add_skill")}</h3>
        <Field label={tr("web.panel.skill_id")}><input aria-label="Skill id" value={skillId} onChange={(event) => setSkillId(event.target.value)} placeholder="e.g. use-uv" autoFocus /></Field>
        <Field label={tr("web.panel.description")}><input aria-label="Skill description" value={description} onChange={(event) => setDescription(event.target.value)} /></Field>
        <Field label={tr("web.panel.skill_body")}><textarea aria-label="Skill instructions" className="mono" value={body} onChange={(event) => setBody(event.target.value)} rows={8} /></Field>
        <div className="dialog-field"><span>{tr("web.panel.scope")}</span><Segmented label={tr("web.panel.scope")} value={scope} onChange={setScope} options={[{ value: "project", label: tr("web.panel.scope_project") }, { value: "user", label: tr("web.panel.scope_user") }]} /></div>
        <div className="dialog-actions">
          <button type="button" className="button" onClick={() => setCreating(false)}>{tr("web.cancel")}</button>
          <button type="button" className="button primary" onClick={() => { save().catch(() => undefined); }}>{tr("web.panel.save_skill")}</button>
        </div>
      </div>}
      {skills.length ? <ul className="cap-list">{skills.map((skill) => {
        const failed = !skill.id;
        const skillScope = String(skill.scope ?? "");
        return <Row key={`${skillScope}-${skill.id ?? skill.error}`} title={failed ? tr("web.panel.skill_error") : String(skill.id)}
          preview={failed ? String(skill.error ?? "") : preview(skill.description)}
          meta={<>{skillScope && <Tag tone="accent">{tr(`web.panel.scope_tag_${skillScope}`)}</Tag>}{Boolean(skill.shadowed) && <Tag tone="warning">{tr("web.panel.shadowed")}</Tag>}{failed && <Tag tone="danger">{tr("web.status.failed")}</Tag>}</>}
          menu={failed ? undefined : [{ label: tr("web.panel.delete"), danger: true, onSelect: () => { remove(skill).catch(() => undefined); } }]} />;
      })}</ul> : !creating && notice.tone !== "busy" && <EmptyState icon={<PuzzlePiece size={22} />} title={tr("web.panel.no_skills")} />}
    </div>}
  </CapabilityPage>;
}

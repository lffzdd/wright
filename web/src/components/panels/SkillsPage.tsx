import { Plus, PuzzlePiece } from "@phosphor-icons/react";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { SkillFileRow, SkillFileView } from "../../types";
import { confirmDialog } from "../ui/dialogs";
import type { MenuEntry } from "../ui/Menu";
import { CapabilityPage, EmptyState, Row, Switch, Tag } from "./capability";
import { noteOf, PageNotice, type Notice } from "./shared";
import { NewSkill, SkillEditor } from "./SkillEditor";

const QUIET: Notice = { tone: "idle", text: "" };

/** Every skill the project can use: read, edit, switch, add and delete them. */
export function SkillsPage({ projectId, onChanged }: { projectId: string | null; onChanged?: () => void }) {
  const tr = useT();
  const [skills, setSkills] = useState<SkillFileRow[]>([]);
  const [errors, setErrors] = useState<string[]>([]);
  const [notice, setNotice] = useState<Notice>(QUIET);
  const [creating, setCreating] = useState(false);
  const [opened, setOpened] = useState<SkillFileView | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const generation = useRef(0);

  const attempt = async (work: () => Promise<void>) => {
    try { await work(); } catch (error) { setNotice(noteOf(error)); }
  };
  const load = () => attempt(async () => {
    const request = ++generation.current;
    if (!projectId) { setNotice(QUIET); return; }
    const result = await api.skillFiles(projectId);
    if (request !== generation.current) return;
    setSkills(result.skills);
    setErrors(result.errors ?? []);
    setNotice(QUIET);
  });
  const loadProject = useEffectEvent(() => {
    if (!projectId) { setNotice(QUIET); return Promise.resolve(); }
    setNotice({ tone: "busy", text: tr("web.panel.loading") });
    return load();
  });
  useEffect(() => {
    generation.current += 1;
    setSkills([]);
    setErrors([]);
    setCreating(false);
    setOpened(null);
    setBusyKey(null);
    loadProject().catch(() => undefined);
  }, [projectId]);

  const open = (skill: SkillFileRow) => attempt(async () => {
    const request = generation.current;
    if (!projectId) return;
    const loaded = await api.skillFile(projectId, skill.id, skill.scope);
    if (request !== generation.current) return;
    setOpened(loaded);
    setNotice(QUIET);
  });
  const toggle = (skill: SkillFileRow, enabled: boolean) => attempt(async () => {
    const key = `${skill.scope}-${skill.id}`;
    if (busyKey === key) return;
    setBusyKey(key);
    try {
      const view = await api.setSkillSwitch(projectId, skill.id, enabled);
      const on = new Map(view.skills.map((item) => [item.id, item.enabled]));
      setSkills((rows) => rows.map((row) => ({ ...row, enabled: on.get(row.id) ?? row.enabled })));
      setNotice(view.locked ? { tone: "error", text: tr("web.skills.locked") } : QUIET);
      onChanged?.();
    } finally {
      setBusyKey((cur) => cur === key ? null : cur);
    }
  });
  const remove = (skill: SkillFileRow) => attempt(async () => {
    const key = `${skill.scope}-${skill.id}`;
    if (!projectId || busyKey === key) return;
    setBusyKey(key);
    try {
      const { file_count: files } = await api.skillFile(projectId, skill.id, skill.scope);
      const ok = await confirmDialog({
        title: tr("web.panel.delete_skill_confirm", { name: skill.id, scope: tr(`web.panel.scope_tag_${skill.scope}`) }),
        message: files > 0 ? tr("web.panel.delete_skill_files", { count: files }) : undefined, danger: true,
      });
      if (!ok) return;
      await api.deleteSkillFile(projectId, skill.id, skill.scope);
      await load();
      onChanged?.();
    } finally {
      setBusyKey((cur) => cur === key ? null : cur);
    }
  });

  const row = (skill: SkillFileRow) => {
    const key = `${skill.scope}-${skill.id}`;
    const busy = busyKey === key;
    const own = skill.scope === "project" || skill.scope === "user";
    const menu: MenuEntry[] = [
      { label: tr(own ? "web.panel.edit" : "web.panel.view"), disabled: busy,
        onSelect: () => { open(skill).catch(() => undefined); } },
    ];
    if (own) {
      menu.push({ label: tr("web.panel.delete"), danger: true, disabled: busy,
        onSelect: () => { remove(skill).catch(() => undefined); } });
    }
    const usable = !skill.shadowed && !skill.error;
    return <Row key={key} title={skill.id} preview={skill.error || skill.description} menu={menu}
      onOpen={() => { open(skill).catch(() => undefined); }}
      meta={<><Tag tone={own ? "accent" : "neutral"}>{tr(`web.panel.scope_tag_${skill.scope}`)}</Tag>
        {skill.shadowed && <Tag tone="warning">{tr("web.panel.shadowed")}</Tag>}
        {skill.error && <Tag tone="danger">{tr("web.panel.skill_error")}</Tag>}</>}
      side={usable && <Switch label={tr("web.skills.toggle", { name: skill.id })} title={tr("web.skills.toggle_hint")}
        checked={skill.enabled} disabled={busy}
        onChange={(next) => { toggle(skill, next).catch(() => undefined); }} />} />;
  };

  let content;
  if (!projectId) {
    content = <EmptyState icon={<PuzzlePiece size={22} />} title={tr("web.panel.no_project")}>
      {tr("web.panel.needs_workspace")}</EmptyState>;
  } else if (opened) {
    content = <SkillEditor key={`${opened.scope}-${opened.id}-${opened.revision}`} projectId={projectId} skill={opened}
      onSaved={(skill) => {
        setOpened(skill);
        load().catch(() => undefined);
        onChanged?.();
      }} onClose={() => setOpened(null)} />;
  } else {
    const custom = skills.filter((item) => item.scope === "project" || item.scope === "user");
    const bundled = skills.filter((item) => item.scope !== "project" && item.scope !== "user");
    const splitGroups = custom.length > 0 && bundled.length > 0;
    content = <div className="cap-stack">
      {creating && <NewSkill projectId={projectId} onCancel={() => setCreating(false)}
        onSaved={() => { setCreating(false); load().catch(() => undefined); onChanged?.(); }} />}
      {splitGroups ? <>
        <section className="cap-group">
          <h2 className="cap-group-head">{tr("web.skills.group_custom")}<span>{custom.length}</span></h2>
          <ul className="cap-list">{custom.map(row)}</ul>
        </section>
        <section className="cap-group">
          <h2 className="cap-group-head">{tr("web.skills.group_bundled")}<span>{bundled.length}</span></h2>
          <ul className="cap-list">{bundled.map(row)}</ul>
        </section>
      </> : skills.length > 0 && <ul className="cap-list">{skills.map(row)}</ul>}
      {errors.map((error) => <p key={error} className="hint">{error}</p>)}
      {!skills.length && !creating && notice.tone !== "busy"
        && <EmptyState icon={<PuzzlePiece size={22} />} title={tr("web.panel.no_skills")} />}
    </div>;
  }
  const canAdd = projectId && !creating && !opened;
  return <CapabilityPage id="skills-title" title={tr("web.panel.skills")}
    subtitle={projectId ? tr("web.panel.skills_hint") : undefined} notice={<PageNotice notice={notice} />}
    actions={canAdd ? <button type="button" className="button primary" onClick={() => setCreating(true)}>
      <Plus size={12} weight="bold" />{tr("web.panel.new_skill")}</button> : undefined}>
    {content}
  </CapabilityPage>;
}

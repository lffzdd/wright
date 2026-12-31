import { useState } from "react";
import { toolsOff } from "../../../blocks";
import { useT } from "../../../i18n";
import type { SkillFileRow } from "../../../types";
import { Icon } from "../../ui/Icon";
import { MenuButton, type MenuEntry } from "../../ui/Menu";
import { Switch } from "../capability";
import { BlockIcon } from "../settings/blocks/BlockIcon";
import { toolGroups } from "../settings/blocks/ToolGroups";
import type { BlocksState } from "../settings/blocks/useBlocks";
import type { SkillFilesState, SkillSwitchesState } from "../settings/resources";
import { Tag } from "../../ui/Tag";

type Row = Pick<SkillFileRow, "id" | "description" | "enabled" | "off_here" | "shadowed" | "error"> & {
  name: string; scope?: SkillFileRow["scope"];
};

const GROUPS = [
  ["own", ["project", "user", "shared"]], ["builtin", ["builtin"]], ["plugin", ["plugin"]],
] as const;
/** These come with the project, so no other one has them. */
const OF_PROJECT: ReadonlyArray<Row["scope"]> = ["project", "shared"];
export const canDelete = (scope: Row["scope"]) => scope === "project" || scope === "user";

/** Every skill there is, each with its switch. A click on one opens its text. */
export function SkillsTab({ files, switches, blocks, onOpen, onRemove }: {
  files: SkillFilesState; switches: SkillSwitchesState; blocks: BlocksState;
  /** Missing without a project, whose folder says where the files are. */
  onOpen?: (skill: SkillFileRow) => void; onRemove: (skill: SkillFileRow) => void;
}) {
  const tr = useT();
  const [busy, setBusy] = useState("");
  const view = switches.data;
  const error = switches.error || files.error;
  if (!view || !files.data) return error ? <p className="settings-problem" role="alert">{error}</p> : null;
  const { skills, errors } = files.data;
  const toggle = (id: string, on: boolean, here = false) => {
    if (busy) return;
    setBusy(id);
    void switches.toggle(id, on, here).finally(() => setBusy(""));
  };
  const switched = new Map(view.skills.map((skill) => [skill.id, skill]));
  // The files say where a skill comes from; the switches say how it stands now.
  const rows: Row[] = onOpen
    ? skills.map((skill) => ({ ...skill, name: skill.id, ...(!skill.shadowed && standing(switched.get(skill.id))) }))
    : view.skills.map((skill) => ({ ...skill, shadowed: false, error: "" }));
  const list = (shown: Row[]) => <ul className="tool-groups">{shown.map((row) => {
    const file = skills.find(({ id, scope }) => id === row.id && scope === row.scope);
    return <SkillRow key={`${row.scope}-${row.id}`} skill={row} disabled={view.locked || busy === row.id}
      onToggle={(on) => toggle(row.id, on)}
      onOnlyHere={file && !OF_PROJECT.includes(row.scope) && !view.locked
        ? () => toggle(row.id, false, true) : undefined}
      onOpen={onOpen && file && (() => onOpen(file))}
      onRemove={file && canDelete(row.scope) ? () => onRemove(file) : undefined} />;
  })}</ul>;
  const loader = blocks.view?.blocks.find(({ id }) => id === "skills");
  return <>
    {view.locked && <p className="hint">{tr("web.skills.locked")}</p>}
    {rows.length === 0 && <p className="rule-empty">{tr("web.skills.none")}</p>}
    {onOpen ? GROUPS.map(([group, scopes]) => {
      const shown = rows.filter(({ scope }) => (scopes as ReadonlyArray<Row["scope"]>).includes(scope));
      return shown.length > 0 && <section key={group} className="tools-section" aria-label={tr(`web.skills.group.${group}`)}>
        <h2>{tr(`web.skills.group.${group}`)}</h2>{list(shown)}</section>;
    }) : list(rows)}
    {[...new Set([...errors, ...view.errors])].map((line) => <p key={line} className="settings-problem">{line}</p>)}
    {/* Loading a skill takes one tool. It needs a place here only to be put on again. */}
    {loader && toolsOff(loader.tools) > 0 && toolGroups({ tr, blocks }, (id) => id === "skills")}
  </>;
}

const standing = (skill?: { enabled: boolean; off_here: boolean }) => (
  skill && { enabled: skill.enabled, off_here: skill.off_here });

function SkillRow({ skill, disabled, onToggle, onOnlyHere, onOpen, onRemove }: {
  skill: Row; disabled: boolean; onToggle: (on: boolean) => void;
  onOnlyHere?: () => void; onOpen?: () => void; onRemove?: () => void;
}) {
  const tr = useT();
  const { name, scope, enabled, error } = skill;
  // Another one of the same name is used in its place, or it does not load: there is nothing to switch.
  const usable = !skill.shadowed && !error;
  const items: MenuEntry[] = [];
  if (onOpen) items.push({ label: tr(onRemove ? "web.panel.edit" : "web.panel.view"), onSelect: onOpen });
  if (usable && enabled && onOnlyHere) {
    items.push({ label: tr("web.skills.only_here"), disabled, onSelect: onOnlyHere });
  }
  if (onRemove) items.push("separator", { label: tr("web.panel.delete"), danger: true, onSelect: onRemove });
  return <li className={`tool-group${enabled && usable ? "" : " off"}`} data-group="knowledge" data-skill={skill.id}>
    <div className="tool-group-head">
      <button type="button" className="tool-group-name" disabled={!onOpen} onClick={onOpen}
        aria-label={onOpen && tr("web.tools.open", { name })}>
        <span className="block-tile"><BlockIcon id="skills" size={15} /></span>
        <span className="tool-group-text"><strong>{name}</strong><span>{error || skill.description}</span></span>
      </button>
      {OF_PROJECT.includes(scope) && <Tag>{tr("web.permissions.scope.project")}</Tag>}
      {skill.shadowed && <Tag tone="warning">{tr("web.panel.shadowed")}</Tag>}
      {error && <Tag tone="danger">{tr("web.panel.skill_error")}</Tag>}
      {skill.off_here && usable && <span className="tool-count">{tr("web.skills.off_here")}</span>}
      {usable && <Switch compact label={tr("web.skills.toggle", { name })} checked={enabled} disabled={disabled} onChange={onToggle} />}
      {items.length > 0 && <MenuButton className="icon-button mcp-actions" header={name}
        label={tr("web.panel.actions_for", { name })} items={items}><Icon name="dots" size={16} /></MenuButton>}
      {onOpen && <Icon name="chevron" size={13} />}
    </div>
  </li>;
}

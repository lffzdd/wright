import { useState } from "react";
import { useT } from "../../../i18n";
import type { SkillView } from "../../../types";
import { Icon } from "../../ui/Icon";
import { Switch } from "../capability";
import { toolsOff } from "../../../blocks";
import { BlockIcon } from "./blocks/BlockIcon";
import { toolGroupEntries } from "./blocks/ToolGroups";
import { toolsSection } from "./blocks/setup";
import { present, type Entry, type SectionContext } from "./entries";
import { TextSetting } from "./fields";
import { McpCard } from "./McpCard";
import type { SkillSwitchesState } from "./resources";
import { SecretRow } from "./SecretField";
import { UserBrowserCard } from "./UserBrowserCard";

/** The tools that come with Wright, block by block, each with the settings that belong to it. */
export function toolsEntries(ctx: SectionContext): Entry[] {
  const { tr } = ctx;
  const timeoutItem = ctx.runtime.item("tools.shell_timeout");
  return toolGroupEntries(ctx, (id) => toolsSection(id) === "tools", {
    shell: present([
      timeoutItem && ctx.row("tools.shell_timeout", {
        control: (props) => <TextSetting item={timeoutItem} {...props} suffix={tr("web.settings.unit_seconds")} />,
      }),
      ctx.row("tools.shell_output"),
    ]),
    edit: present([ctx.row("tools.check_edits")]),
    web: present([
      ctx.row("tools.web_search"),
      ...["TAVILY_API_KEY", "BRAVE_API_KEY"].map((name): Entry => ({
        id: name, terms: `${name} ${tr("web.tools.search_key")}`,
        node: <SecretRow name={name} hint={tr(`web.tools.key.${name}`)} secrets={ctx.secrets} />,
      })),
    ]),
    browser: [{ id: "user-browser", terms: `${tr("web.browser.title")} browser extension`,
      node: <UserBrowserCard run={ctx.run} permissions={ctx.permissions} /> }],
  });
}

export function mcpEntries(ctx: SectionContext): Entry[] {
  const { tr } = ctx;
  const terms = [tr("web.mcp.title"), "MCP mcp.json", ...(ctx.mcp.data?.servers ?? []).map((server) => server.name)];
  return [{
    id: "mcp", terms: terms.join(" "),
    node: <McpCard key={ctx.projectId ?? ""} mcp={ctx.mcp} hasProject={Boolean(ctx.projectId)} added={ctx.addedMcp}
      live={ctx.liveMcp} plugins={ctx.plugins.data?.plugins ?? []} openPlugins={() => ctx.openSection("plugins")} />,
  }, ...toolGroupEntries(ctx, (id) => id === "mcp")];
}

export function skillsEntries(ctx: SectionContext): Entry[] {
  const skills = ctx.skills.data?.skills ?? [];
  const loader = ctx.blocks.view?.blocks.find(({ id }) => id === "skills");
  const terms = [ctx.tr("web.skills.title"), "skills.disabled", ...skills.map((skill) => `${skill.id} ${skill.name}`)].join(" ");
  return [
    { id: "skills", terms, node: <SkillsCard skills={ctx.skills} onOpenSkills={ctx.onOpenSkills} /> },
    // Loading a skill takes one tool. It needs a place here only to be put on again.
    ...(loader && toolsOff(loader.tools) ? toolGroupEntries(ctx, (id) => id === "skills") : []),
  ];
}

function SkillsCard({ skills, onOpenSkills }: { skills: SkillSwitchesState; onOpenSkills?: () => void }) {
  const tr = useT();
  const [busyId, setBusyId] = useState<string | null>(null);
  const view = skills.data;
  if (!view) return skills.error ? <p className="settings-problem" role="alert">{skills.error}</p> : null;
  const toggleSkill = (id: string, next: boolean) => {
    if (busyId === id) return;
    setBusyId(id);
    skills.toggle(id, next).catch(() => undefined).finally(() => setBusyId((cur) => cur === id ? null : cur));
  };
  return <div className="skill-switches">
    {view.locked && <p className="hint">{tr("web.skills.locked")}</p>}
    {view.skills.length === 0 && <p className="hint">{tr("web.skills.none")}</p>}
    {view.skills.length > 0 && <ul className="tool-groups">
      {view.skills.map((skill) => <SkillRow key={skill.id} skill={skill} disabled={view.locked || busyId === skill.id}
        onToggle={(next) => toggleSkill(skill.id, next)} />)}</ul>}
    {view.errors.map((error) => <p key={error} className="settings-problem">{error}</p>)}
    {onOpenSkills && <button type="button" className="button sbtn skill-files-open" onClick={onOpenSkills}>
      {tr("web.skills.manage_open")}<Icon name="chevron" size={12} />
    </button>}
  </div>;
}

/** Like a group of tools: one line, and opened, all of what the model reads about it. */
function SkillRow({ skill, disabled, onToggle }: {
  skill: SkillView; disabled: boolean; onToggle: (next: boolean) => void;
}) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const name = skill.name || skill.id;
  return <li className="tool-group" data-group="knowledge" data-skill={skill.id}>
    <div className="tool-group-head">
      <button type="button" className="tool-group-name" aria-expanded={open}
        aria-label={tr("web.tools.show_group", { name })} onClick={() => setOpen(!open)}>
        <span className="block-tile"><BlockIcon id="skills" size={15} /></span>
        <span className="tool-group-text"><strong>{name}</strong>{!open && <span>{skill.description}</span>}</span>
      </button>
      <Switch compact label={tr("web.skills.toggle", { name })} checked={skill.enabled} disabled={disabled} onChange={onToggle} />
      <Icon name="chevron" size={13} className={open ? "turned" : ""} />
    </div>
    {open && <p className="hint skill-about">{skill.description}</p>}
  </li>;
}

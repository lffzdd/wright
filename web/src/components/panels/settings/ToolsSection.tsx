import { useState } from "react";
import { useT } from "../../../i18n";
import { Icon } from "../../ui/Icon";
import { Switch } from "../capability";
import { toolsOff } from "../../../blocks";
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
    {view.skills.map((skill) => <div key={skill.id} className="settings-row srow">
      <div className="runtime-meta row-txt">
        <span className="settings-label row-t">{skill.name || skill.id}</span>
        {skill.description && <p className="hint">{skill.description}</p>}
      </div>
      <Switch label={tr("web.skills.toggle", { name: skill.name || skill.id })} checked={skill.enabled}
        disabled={view.locked || busyId === skill.id} onChange={(next) => toggleSkill(skill.id, next)} />
    </div>)}
    {view.errors.map((error) => <p key={error} className="settings-problem">{error}</p>)}
    {onOpenSkills && <button type="button" className="button sbtn skill-files-open" onClick={onOpenSkills}>
      {tr("web.skills.manage_open")}<Icon name="chevron" size={12} />
    </button>}
  </div>;
}

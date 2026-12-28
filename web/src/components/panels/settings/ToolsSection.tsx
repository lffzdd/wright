import { useState } from "react";
import { useT } from "../../../i18n";
import { toolLabel } from "../../cards/toolKinds";
import { Icon, type IconName } from "../../ui/Icon";
import { Switch } from "../capability";
import { present, type Entry, type SectionContext } from "./entries";
import { TextSetting } from "./fields";
import { HooksCard } from "./HooksCard";
import { McpCard } from "./McpCard";
import type { SkillSwitchesState } from "./resources";
import { SecretRow } from "./SecretField";
import { UserBrowserCard } from "./UserBrowserCard";

const TOOL_ICONS = {
  read: "eye",
  grep: "search",
  glob: "folder",
  edit: "edit",
  write: "filePlus",
  shell: "terminal",
  web_fetch: "globe",
  browser_open: "globe",
  spawn_agent: "sparkle",
} as const satisfies Record<string, IconName>;

export function toolsEntries(ctx: SectionContext): Entry[] {
  const { tr } = ctx;
  const searchKeys = ["TAVILY_API_KEY", "BRAVE_API_KEY"];
  const skillTerms = [tr("web.skills.title"), "skills.disabled", ...(ctx.skills.data?.skills ?? []).map((skill) => `${skill.id} ${skill.name}`)].join(" ");
  const disabled = ctx.runtime.item("tools.disabled");
  const off = Array.isArray(disabled?.value) ? disabled.value.map(String) : [];
  const tools = disabled ? Object.entries(TOOL_ICONS).map(([name, icon]): Entry => {
    const label = toolLabel(name);
    const hint = tr(`web.tools.builtin.${name}`);
    return {
      id: name, group: "builtins", terms: [name, label, hint].join(" "),
      node: <BuiltinToolRow name={name} icon={icon} label={label} hint={hint}
        checked={!off.includes(name)} disabled={disabled.env_override}
        onToggle={(enabled) => ctx.runtime.save("tools.disabled",
          enabled ? off.filter((item) => item !== name) : [...off, name], "user")} />,
    };
  }) : [];
  const timeoutItem = ctx.runtime.item("tools.shell_timeout");
  return present([
    ...tools,
    { id: "user-browser", group: "browser", terms: `${tr("web.browser.title")} ${tr("web.settings.group.browser")} browser extension`,
      node: <UserBrowserCard run={ctx.run} permissions={ctx.permissions} /> },
    timeoutItem && ctx.row("tools.shell_timeout", {
      control: (props) => <TextSetting item={timeoutItem} {...props} suffix={tr("web.settings.unit_seconds")} />,
    }, "shell"),
    ctx.row("tools.shell_output", {}, "shell"),
    ctx.row("tools.check_edits", {}, "edit"),
    ctx.row("tools.web_search", {}, "search"),
    ...searchKeys.map((name): Entry => ({
      id: name, group: "search", terms: `${name} ${tr("web.tools.search_key")}`,
      node: <SecretRow name={name} hint={tr(`web.tools.key.${name}`)} secrets={ctx.secrets} />,
    })),
    { id: "skills", group: "skills", terms: skillTerms, node: <SkillsCard skills={ctx.skills} onOpenSkills={ctx.onOpenSkills} /> },
    ctx.row("hooks.config", {}, "hooks"),
    { id: "hooks-list", group: "hooks", terms: `${tr("web.hooks.title")} hooks`, node: <HooksCard hooks={ctx.hooks} /> },
  ]);
}

export function mcpEntries(ctx: SectionContext): Entry[] {
  const { tr } = ctx;
  const terms = [tr("web.mcp.title"), "MCP mcp.json", ...(ctx.mcp.data?.servers ?? []).map((server) => server.name)];
  return [{
    id: "mcp", terms: terms.join(" "),
    node: <McpCard key={ctx.projectId ?? ""} mcp={ctx.mcp} hasProject={Boolean(ctx.projectId)}
      live={ctx.liveMcp} plugins={ctx.plugins.data?.plugins ?? []} keysGoTo={ctx.secrets.data?.storage}
      openPlugins={() => ctx.openSection("plugins")} />,
  }];
}

function BuiltinToolRow({ name, icon, label, hint, checked, disabled, onToggle }: {
  name: string; icon: IconName; label: string; hint: string; checked: boolean; disabled: boolean;
  onToggle: (enabled: boolean) => Promise<boolean>;
}) {
  const tr = useT();
  const [pending, setPending] = useState(false);
  const handleToggle = (enabled: boolean) => {
    if (pending) return;
    setPending(true);
    void onToggle(enabled).finally(() => setPending(false));
  };
  return <div className="settings-row srow" data-tool={name}>
    <div className="runtime-meta row-txt">
      <div className="row-t settings-tool-title">
        <span className="settings-tool-icon" aria-hidden="true"><Icon name={icon} size={13} /></span>
        <code>{label}</code>
      </div>
      <p className="hint">{hint}</p>
    </div>
    <Switch label={tr("web.tools.toggle", { name: label })} checked={checked}
      disabled={disabled || pending} onChange={handleToggle} />
  </div>;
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

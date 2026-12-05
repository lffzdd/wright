import { useT } from "../../../i18n";
import { toolLabel } from "../../cards/toolKinds";
import { confirmDialog } from "../../ui/dialogs";
import { Icon, type IconName } from "../../ui/Icon";
import { Switch, Tag } from "../capability";
import { present, type Entry, type SectionContext } from "./entries";
import { TextSetting } from "./fields";
import { McpCard } from "./McpCard";
import type { HooksState, SkillSwitchesState } from "./resources";
import { SecretRow } from "./SecretField";

const TOOL_ICONS = {
  read: "eye",
  grep: "search",
  glob: "folder",
  edit: "edit",
  write: "filePlus",
  shell: "terminal",
  web_fetch: "globe",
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
      node: <div className="settings-row srow">
        <div className="runtime-meta row-txt">
          <div className="row-t settings-tool-title">
            <span className="settings-tool-icon" aria-hidden="true"><Icon name={icon} size={13} /></span>
            <code>{label}</code>
          </div>
          <p className="hint">{hint}</p>
        </div>
        <Switch label={tr("web.tools.toggle", { name: label })} checked={!off.includes(name)}
          disabled={disabled.env_override} onChange={(enabled) => void ctx.runtime.save("tools.disabled",
            enabled ? off.filter((item) => item !== name) : [...off, name], "user")} />
      </div>,
    };
  }) : [];
  const timeoutItem = ctx.runtime.item("tools.shell_timeout");
  return present([
    ...tools,
    timeoutItem && ctx.row("tools.shell_timeout", {
      control: (props) => <TextSetting item={timeoutItem} {...props} suffix={tr("web.settings.unit_seconds")} />,
    }, "shell"),
    ctx.row("tools.shell_output", {}, "shell"),
    ctx.row("tools.web_search", {}, "search"),
    ...searchKeys.map((name): Entry => ({
      id: name, group: "search", terms: `${name} ${tr("web.tools.search_key")}`,
      node: <SecretRow name={name} hint={tr(`web.tools.key.${name}`)} secrets={ctx.secrets} />,
    })),
    { id: "skills", group: "skills", terms: skillTerms, node: <SkillsCard skills={ctx.skills} onOpenSkills={ctx.onOpenSkills} /> },
    ctx.row("hooks.config", {}, "hooks"),
    { id: "hooks-list", group: "hooks", terms: `${tr("web.hooks.title")} hooks`, node: <HooksList hooks={ctx.hooks} /> },
  ]);
}

export function mcpEntries(ctx: SectionContext): Entry[] {
  const { tr } = ctx;
  const terms = [tr("web.mcp.title"), "MCP mcp.json", ...(ctx.mcp.data?.servers ?? []).map((server) => server.name)];
  const trustItem = ctx.runtime.item("mcp.trust_project");
  const onTrustProject = trustItem && !trustItem.env_override ? async () => {
    const ok = await confirmDialog({
      title: tr("web.permissions.confirm.mcp.trust_project"),
      message: tr("web.permissions.confirm.mcp.trust_project.hint"),
      danger: true,
    });
    if (ok) await ctx.runtime.save("mcp.trust_project", true, "user");
  } : undefined;
  return [{
    id: "mcp", terms: terms.join(" "),
    node: <McpCard key={ctx.projectId ?? ""} mcp={ctx.mcp} hasProject={Boolean(ctx.projectId)}
      live={ctx.liveMcp} onTrustProject={onTrustProject} />,
  }];
}

function SkillsCard({ skills, onOpenSkills }: { skills: SkillSwitchesState; onOpenSkills?: () => void }) {
  const tr = useT();
  const view = skills.data;
  if (!view) return skills.error ? <p className="settings-problem settings-gated" role="alert">{skills.error}</p> : null;
  return <div className="skill-switches">
    {view.locked && <p className="hint settings-gated">{tr("web.skills.locked")}</p>}
    {view.skills.length === 0 && <p className="hint settings-gated">{tr("web.skills.none")}</p>}
    {view.skills.map((skill) => <div key={skill.id} className="settings-row srow">
      <div className="runtime-meta row-txt">
        <span className="settings-label row-t">{skill.name || skill.id}</span>
        {skill.description && <p className="hint">{skill.description}</p>}
      </div>
      <Switch label={tr("web.skills.toggle", { name: skill.name || skill.id })} checked={skill.enabled} disabled={view.locked}
        onChange={(next) => { skills.toggle(skill.id, next).catch(() => undefined); }} />
    </div>)}
    {view.errors.map((error) => <p key={error} className="settings-problem settings-gated">{error}</p>)}
    {onOpenSkills && <button type="button" className="button sbtn skill-files-open" onClick={onOpenSkills}>
      {tr("web.skills.manage_open")}<Icon name="chevron" size={12} />
    </button>}
  </div>;
}

function HooksList({ hooks }: { hooks: HooksState }) {
  const tr = useT();
  const view = hooks.data;
  if (!view) return null;
  if (view.error) return <p className="settings-problem settings-gated" role="alert">{view.error}</p>;
  if (!view.hooks.length) return <p className="hint settings-gated">{tr(view.path ? "web.hooks.empty" : "web.hooks.none")}</p>;
  return <ul className="hook-list">
    {view.hooks.map((hook, index) => <li key={`${hook.event}-${index}`}>
      <Tag>{hook.event}</Tag>
      <span className="settings-label row-t">{hook.name}</span>
      {hook.matcher !== "*" && <span className="hint">{tr("web.hooks.matcher", { matcher: hook.matcher })}</span>}
      <code>{hook.command.join(" ")}</code>
    </li>)}
  </ul>;
}

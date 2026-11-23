import { Icon, type IconName } from "../../ui/Icon";
import { useState, type FormEvent } from "react";
import { useT } from "../../../i18n";
import type { PermissionRuleRow, SettingScope } from "../../../types";
import { confirmDialog } from "../../ui/dialogs";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { Select } from "../../ui/Select";
import { Switch, Tag } from "../capability";
import { present, type Entry, type SectionContext } from "./entries";
import type { PermissionDefaultsState } from "./resources";

/** Values that loosen access ask first. */
const RISKY: Record<string, string> = {
  "sandbox.default_execution": "host",
  "sandbox.network_policy": "allow",
  "mcp.trust_project": "true",
};

export function permissionsEntries(ctx: SectionContext): Entry[] {
  const { tr } = ctx;
  const confirmRisky = (key: string) => async (value: unknown) => {
    if (String(value) !== RISKY[key]) return true;
    return confirmDialog({ title: tr(`web.permissions.confirm.${key}`), message: tr(`web.permissions.confirm.${key}.hint`), danger: true });
  };
  const modeTerms = [tr("web.permissions.mode"), tr("web.permissions.mode_hint"), ...["default", "acceptEdits", "plan", "bypass"]
    .map((mode) => tr(`web.permissions.mode.${mode}`))].join(" ");
  const ruleTerms = [tr("web.permissions.rules"), tr("web.permissions.rules_hint"), "deny ask allow",
    ...(ctx.permissions.data?.rules ?? []).map((rule) => rule.text)].join(" ");
  return present([
    { id: "mode", group: "defaults", terms: modeTerms, node: <DefaultModeRow permissions={ctx.permissions} /> },
    { id: "rules", group: "rules", terms: ruleTerms, node: <RulesCard key={ctx.projectId ?? ""} permissions={ctx.permissions} hasProject={Boolean(ctx.projectId)} /> },
    ctx.row("sandbox.default_execution", {
      confirm: confirmRisky("sandbox.default_execution"),
      control: ({ label, stored, disabled, apply }) => {
        const current = ctx.runtime.item("sandbox.default_execution")?.value === "host" ? "host" : "sandbox";
        const value = stored === "host" || stored === "sandbox" ? stored : current;
        return <SegmentedControl value={value} ariaLabel={label} disabled={disabled}
          options={["sandbox", "host"].map((option) => ({ value: option, label: tr(`web.execution_short.${option}`) }))}
          onChange={apply} />;
      },
    }, "sandbox"),
    ctx.row("sandbox.egress", {}, "sandbox"),
    ctx.row("sandbox.network_policy", {
      confirm: confirmRisky("sandbox.network_policy"),
      control: ({ label, stored, disabled, apply }) => {
        const choices = ["allow", "ask", "deny"];
        const effective = ctx.runtime.item("sandbox.network_policy")?.value;
        const current = typeof stored === "string" ? stored : effective;
        const value = typeof current === "string" && choices.includes(current) ? current : "ask";
        return <SegmentedControl value={value} ariaLabel={label} disabled={disabled}
          options={choices.map((option) => ({ value: option, label: tr(`web.setting.choice.sandbox.network_policy.${option}`) }))}
          onChange={apply} />;
      },
    }, "sandbox"),
    ctx.row("mcp.trust_project", { confirm: confirmRisky("mcp.trust_project") }, "sandbox"),
  ]);
}

function DefaultModeRow({ permissions }: { permissions: PermissionDefaultsState }) {
  const tr = useT();
  const view = permissions.data;
  const change = async (mode: string) => {
    if (mode === "bypass") {
      const ok = await confirmDialog({ title: tr("web.permissions.confirm.bypass"), message: tr("web.permissions.confirm.bypass.hint"), danger: true });
      if (!ok) return;
    }
    await permissions.setMode(mode);
  };
  return <div className="settings-row runtime-row srow stack">
    <div className="runtime-meta row-txt">
      <span className="settings-label row-t">{tr("web.permissions.mode")}</span>
      <p className="hint">{tr("web.permissions.mode_hint")}</p>
      {permissions.error && <p className="settings-problem" role="alert">{permissions.error}</p>}
    </div>
    {view && <div className="opts" role="radiogroup" aria-label={tr("web.permissions.mode")}>
      {view.modes.map((mode) => {
        const icon = MODE_ICONS[mode] ?? "shield";
        return <button key={mode} type="button" role="radio" aria-checked={view.mode === mode}
          className="opt" onClick={() => { if (mode !== view.mode) void change(mode); }}>
          <span className="opt-ic"><Icon name={icon} size={16} /></span>
          <span className="opt-main"><b>{tr(`web.permissions.mode.${mode}`)}</b>
            <small>{tr(`web.permissions.mode.${mode}.hint`)}</small></span>
          <span className="radio" aria-hidden="true" />
        </button>;
      })}
    </div>}
  </div>;
}

const MODE_ICONS: Record<string, IconName> = {
  default: "shield", acceptEdits: "zap", plan: "compass", bypass: "shieldCheck",
};

const effectIcon = (effect: string): IconName => {
  if (effect === "allow") return "shieldCheck";
  if (effect === "deny") return "x";
  return "shield";
};

const EFFECTS: Array<PermissionRuleRow["effect"]> = ["deny", "ask", "allow"];

type Effect = PermissionRuleRow["effect"];

function RulesCard({ permissions, hasProject }: { permissions: PermissionDefaultsState; hasProject: boolean }) {
  const tr = useT();
  const [effect, selectEffect] = useState<Effect>("allow");
  const view = permissions.data;
  if (!view) return null;
  const remove = async (rule: PermissionRuleRow) => {
    const ok = await confirmDialog({ title: tr("web.permissions.remove_confirm", { rule: rule.text }), message: tr("web.permissions.remove_hint") });
    if (ok) await permissions.removeRule(rule.scope, rule.id);
  };
  const rules = view.rules.filter((rule) => rule.effect === effect && rule.scope !== "session");
  const own = rules.filter((rule) => !rule.locked);
  const builtin = rules.filter((rule) => rule.locked);
  const item = (rule: PermissionRuleRow) => <RuleItem key={`${rule.scope}-${rule.id}`} rule={rule}
    onRemove={() => { void remove(rule); }} />;
  return <div className="permission-rules rule-ed">
    <div className="permission-rule-head">
      <SegmentedControl ariaLabel={tr("web.permissions.rules")} value={effect} onChange={selectEffect}
        options={EFFECTS.map((value) => {
          const count = view.rules.filter((rule) => rule.effect === value && rule.scope !== "session").length;
          return {
            value,
            ariaLabel: tr(`web.permissions.effect.${value}`),
            label: <>
              <Icon name={effectIcon(value)} size={13} />
              <span>{tr(`web.permissions.effect.${value}`)}</span>
              <span className="seg-n">{count}</span>
            </>,
          };
        })} />
    </div>
    <div className="permission-rule-group">
      <p className="hint">{tr(`web.permissions.effect.${effect}.hint`)}</p>
      {own.length > 0 && <ul className="permission-rule-list rules">{own.map(item)}</ul>}
      {!rules.length && <p className="hint permission-rule-empty rule-empty">{tr(`web.permissions.effect.${effect}.empty`)}</p>}
      {builtin.length > 0 && <details className="permission-builtin">
        <summary className="hint">{tr("web.permissions.builtin_count", { count: builtin.length })}</summary>
        <ul className="permission-rule-list rules">{builtin.map(item)}</ul>
      </details>}
    </div>
    {effect === "allow"
      ? <AddAllowForm permissions={permissions} hasProject={hasProject} />
      : <AddRuleForm permissions={permissions} hasProject={hasProject} effect={effect} />}
    <p className="hint runtime-path">{tr("web.permissions.file", { path: view.path })}</p>
  </div>;
}

function RuleItem({ rule, onRemove }: { rule: PermissionRuleRow; onRemove: () => void }) {
  const tr = useT();
  const scopeTag = rule.locked ? tr("web.permissions.builtin") : tr(`web.permissions.scope.${rule.scope}`);
  return <li className={`permission-rule rule ${rule.effect}`} title={rule.description}>
    <Icon name={effectIcon(rule.effect)} size={13} />
    <code>{rule.text}</code>
    <Tag tone={rule.scope === "project" ? "accent" : "neutral"}>{scopeTag}</Tag>
    {rule.locked
      ? <span className="settings-lock" role="img" aria-label={tr("web.permissions.locked")} title={tr("web.permissions.locked")}><Icon name="key" size={13} /></span>
      : <button type="button" className="icon-button icon-btn" aria-label={tr("web.permissions.remove", { rule: rule.text })} onClick={onRemove}>
        <Icon name="x" size={12} />
      </button>}
  </li>;
}

function AddRuleForm({ permissions, hasProject, effect }: { permissions: PermissionDefaultsState; hasProject: boolean; effect: "deny" | "ask" }) {
  const tr = useT();
  const [text, setText] = useState("");
  const [scope, setScope] = useState<SettingScope>(hasProject ? "project" : "user");
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!text.trim()) return;
    if (await permissions.addRule({ effect, scope, text: text.trim() })) setText("");
  };
  const scopes = hasProject ? ["project", "user"] as SettingScope[] : ["user"] as SettingScope[];
  return <form className="permission-rule-add rule-add" onSubmit={(event) => { submit(event).catch(() => undefined); }}>
    <Select className="field-select" ariaLabel={tr("web.permissions.add_scope")} value={scope}
      onChange={(next) => setScope(next as SettingScope)}
      options={scopes.map((value) => ({ value, label: tr(`web.permissions.scope.${value}`) }))} />
    <input className="mono-input" aria-label={tr("web.permissions.add_rule")} placeholder={tr("web.permissions.add_placeholder")}
      value={text} spellCheck={false} onChange={(event) => setText(event.target.value)} />
    <button type="submit" className="button" disabled={!text.trim()}><Icon name="plus" size={14} />{tr("web.permissions.add")}</button>
  </form>;
}

function AddAllowForm({ permissions, hasProject }: { permissions: PermissionDefaultsState; hasProject: boolean }) {
  const tr = useT();
  const [path, setPath] = useState("");
  const [kind, setKind] = useState("file");
  const [write, setWrite] = useState(false);
  const [scope, setScope] = useState<SettingScope>(hasProject ? "project" : "user");
  const fileResource = kind === "file" || kind === "directory";
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const target = path.trim();
    if (!target) return;
    const operations = write ? ["file_read", "file_write"] : ["file_read"];
    const confirmed = await confirmDialog({
      title: tr("web.permissions.allow_confirm"),
      message: [target, tr(`web.grant_kind.${kind}`), tr(`web.grant_group.${scope}`),
        fileResource ? operations.map((operation) => tr(`web.operation.${operation}`)).join(", ")
          : tr(`web.permissions.allow_${kind}_help`)].join(" · "),
      danger: true,
    });
    const resource: Record<string, unknown> = { kind };
    if (kind === "command") resource.command = target;
    else if (kind === "network") resource.host = target;
    else Object.assign(resource, { path: target, operations });
    if (confirmed && await permissions.addAllow(scope, resource)) setPath("");
  };
  return <form className="permission-rule-add rule-add allow-rule-add" onSubmit={(event) => void submit(event)}>
    <Select className="field-select" ariaLabel={tr("web.permissions.allow_resource")} value={kind} onChange={setKind}
      options={["file", "directory", "command", "network"].map((value) => ({ value, label: tr(`web.grant_kind.${value}`) }))} />
    <Select className="field-select" ariaLabel={tr("web.permissions.add_scope")} value={scope}
      onChange={(next) => setScope(next as SettingScope)}
      options={(hasProject ? ["project", "user"] : ["user"]).map((value) => ({
        value, label: tr(`web.permissions.scope.${value}`),
      }))} />
    <input className="mono-input" aria-label={tr(fileResource ? "web.permissions.allow_path" : "web.permissions.add_rule")}
      placeholder={fileResource ? undefined : tr(`web.permissions.allow_${kind}_example`)} value={path}
      onChange={(event) => setPath(event.target.value)} />
    {fileResource && <label className="allow-write">
      <Switch label={tr("web.operation.file_write")} checked={write} onChange={setWrite} />
      {tr("web.operation.file_write")}
    </label>}
    <button type="submit" className="button" disabled={!path.trim()}><Icon name="plus" size={14} />{tr("web.permissions.add")}</button>
  </form>;
}

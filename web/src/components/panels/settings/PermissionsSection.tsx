import { RowTip } from "./fields";
import { useState } from "react";
import { useT } from "../../../i18n";
import type { PermissionRuleRow } from "../../../types";
import { confirmDialog } from "../../ui/dialogs";
import { Icon, type IconName } from "../../ui/Icon";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { permissionModeIconName } from "../../permissions/permissionModes";
import { Switch } from "../capability";
import { present, type Entry, type SectionContext } from "./entries";
import { FoldRow } from "./FoldRow";
import { SentenceList } from "./SentenceList";
import { PermissionRuleForm } from "./PermissionRuleForm";
import type { PermissionDefaultsState } from "./resources";
import { Tag } from "../../ui/Tag";

/** Values that loosen access ask first. */
const RISKY: Record<string, string> = {
  "sandbox.default_execution": "host",
  "sandbox.network_policy": "allow",
  "sandbox.local_servers": "true",
};

/** What the reviewer of auto mode goes by, besides its built-in lists. */
const AUTO_LISTS = ["auto_mode.environment", "auto_mode.allow", "auto_mode.block", "auto_mode.never"];

const listed = (stored: unknown) => (Array.isArray(stored) ? stored.map(String) : []);

/** What a closed row says about its list. */
const countIn = (tr: SectionContext["tr"], count: number) => (
  tr(count ? "web.settings.fold.count" : "web.settings.fold.none", { count }));

export function permissionsEntries(ctx: SectionContext): Entry[] {
  const { tr } = ctx;
  const confirmRisky = (key: string) => async (value: unknown) => {
    if (String(value) !== RISKY[key]) return true;
    return confirmDialog({ title: tr(`web.permissions.confirm.${key}`), message: tr(`web.permissions.confirm.${key}.hint`), danger: true });
  };
  const modeTerms = [tr("web.permissions.mode"), tr("web.permissions.mode_hint"), ...["default", "acceptEdits", "auto", "plan", "bypass"]
    .map((mode) => tr(`web.permissions.mode.${mode}`))].join(" ");
  const ruleTerms = [tr("web.permissions.rules"), tr("web.permissions.rules_hint"), "deny ask allow",
    ...(ctx.permissions.data?.rules ?? []).map((rule) => rule.text)].join(" ");
  const inHost = ctx.runtime.item("sandbox.default_execution")?.value === "host";
  const legacyEgress = ctx.runtime.item("sandbox.egress")?.value === "legacy";
  return present([
    { id: "mode", group: "defaults", terms: modeTerms, node: <DefaultModeRow permissions={ctx.permissions} /> },
    { id: "read_only", group: "defaults", terms: [tr("web.permissions.read_only"), tr("web.permissions.read_only_hint")].join(" "),
      node: <ReadOnlyCommandsRow permissions={ctx.permissions} /> },
    { id: "rules", group: "rules", terms: ruleTerms, node: <RulesCard key={ctx.projectId ?? ""} permissions={ctx.permissions} hasProject={Boolean(ctx.projectId)} /> },
    ...AUTO_LISTS.map((key) => ctx.row(key, {
      fold: (stored) => countIn(tr, listed(stored).length),
      control: ({ label, stored, disabled, apply }) => <SentenceList label={label} disabled={disabled} apply={apply}
        example={tr(`web.setting.${key}.example`)} stored={listed(stored)} />,
    }, "auto_mode")),
    ctx.row("auto_mode.timeout", {}, "auto_mode"),
    ctx.row("sandbox.default_execution", {
      confirm: confirmRisky("sandbox.default_execution"),
      control: ({ label, stored, disabled, apply }) => {
        const current = inHost ? "host" : "sandbox";
        const value = stored === "host" || stored === "sandbox" ? stored : current;
        return <SegmentedControl value={value} ariaLabel={label} disabled={disabled}
          options={["sandbox", "host"].map((option) => ({ value: option, label: tr(`web.execution_short.${option}`) }))}
          onChange={apply} />;
      },
    }, "sandbox"),
    ctx.row("sandbox.network_policy", {
      dim: inHost || legacyEgress,
      confirm: confirmRisky("sandbox.network_policy"),
      control: ({ label, stored, disabled, apply }) => {
        const choices = ["deny", "ask", "allow"];
        const effective = ctx.runtime.item("sandbox.network_policy")?.value;
        const current = typeof stored === "string" ? stored : effective;
        const value = typeof current === "string" && choices.includes(current) ? current : "ask";
        return <SegmentedControl value={value} ariaLabel={label} disabled={disabled}
          options={choices.map((option) => ({ value: option, label: tr(`web.setting.choice.sandbox.network_policy.${option}`) }))}
          onChange={apply} />;
      },
    }, "sandbox"),
    ctx.row("sandbox.package_registries", { dim: inHost || legacyEgress }, "sandbox"),
    ctx.row("sandbox.local_servers", { dim: inHost, confirm: confirmRisky("sandbox.local_servers") }, "sandbox"),
    ctx.row("sandbox.shared_tmp", {}, "sandbox"),
    ctx.row("sandbox.cache_limit_gb", {}, "sandbox"),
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
  return <div className="settings-row runtime-row srow stack perm-mode-row">
    {permissions.error && <p className="settings-problem" role="alert">{permissions.error}</p>}
    {view && <div className="opts" role="radiogroup" aria-label={tr("web.permissions.mode")}>
      {view.modes.map((mode) => {
        const icon = permissionModeIconName(mode);
        return <button key={mode} type="button" role="radio" aria-checked={view.mode === mode}
          className={`opt${mode === "bypass" ? " opt-danger" : ""}`} onClick={() => { if (mode !== view.mode) void change(mode); }}>
          <span className="opt-ic"><Icon name={icon} size={16} /></span>
          <span className="opt-main"><b>{tr(`web.permissions.mode.${mode}`)}</b>
            <small>{tr(`web.permissions.mode.${mode}.hint`)}</small></span>
          <span className="radio" aria-hidden="true" />
        </button>;
      })}
    </div>}
  </div>;
}

/** Sandboxed read-only commands skip the prompt; their list sits with the built-in allow rules. */
function ReadOnlyCommandsRow({ permissions }: { permissions: PermissionDefaultsState }) {
  const tr = useT();
  const view = permissions.data;
  if (!view) return null;
  const enabled = view.read_only_commands !== false;
  return <div className="settings-row srow">
    <div className="runtime-meta row-txt">
      <div className="row-t">{tr("web.permissions.read_only")}<RowTip text={tr("web.permissions.read_only_hint")} /></div>
    </div>
    <Switch label={tr("web.permissions.read_only")} checked={enabled}
      onChange={(next) => { permissions.setReadOnlyCommands(next).catch(() => undefined); }} />
  </div>;
}

const effectIcon = (effect: string): IconName => {
  if (effect === "allow") return "shieldCheck";
  if (effect === "deny") return "x";
  return "shield";
};

const EFFECTS: Array<PermissionRuleRow["effect"]> = ["allow", "ask", "deny"];

type Effect = PermissionRuleRow["effect"];

function RulesCard({ permissions, hasProject }: { permissions: PermissionDefaultsState; hasProject: boolean }) {
  if (!permissions.data) return null;
  return EFFECTS.map((effect) => (
    <RulesOf key={effect} effect={effect} permissions={permissions} hasProject={hasProject} />));
}

/** The rules of one kind: one line until they are opened. */
function RulesOf({ effect, permissions, hasProject }: {
  effect: Effect; permissions: PermissionDefaultsState; hasProject: boolean;
}) {
  const tr = useT();
  const [adding, setAdding] = useState(false);
  const rules = (permissions.data?.rules ?? []).filter((rule) => rule.effect === effect && rule.scope !== "session");
  const ordered = [...rules.filter((rule) => !rule.locked), ...rules.filter((rule) => rule.locked)];
  const remove = async (rule: PermissionRuleRow) => {
    const ok = await confirmDialog({
      title: tr("web.permissions.remove_confirm", { rule: rule.text }), message: tr("web.permissions.remove_hint") });
    if (ok) await permissions.removeRule(rule.scope, rule.id);
  };
  return <FoldRow name={tr(`web.permissions.effect.${effect}`)} icon={<Icon name={effectIcon(effect)} size={14} />}
    says={countIn(tr, ordered.length)}>
    <div className="permission-rules rule-ed">
      {ordered.length > 0 && <ul className="permission-rule-list rules permission-rule-scroll">
        {ordered.map((rule) => <RuleItem key={`${rule.scope}-${rule.id}`} rule={rule}
          onRemove={() => { void remove(rule); }} />)}
      </ul>}
      {adding ? <PermissionRuleForm effect={effect} permissions={permissions}
        hasProject={hasProject} onDone={() => setAdding(false)} />
        : <button type="button" className="button sbtn rule-add" onClick={() => setAdding(true)}>
          <Icon name="plus" size={14} />{tr("web.permissions.add")}</button>}
    </div>
  </FoldRow>;
}

function RuleItem({ rule, onRemove }: { rule: PermissionRuleRow; onRemove: () => void }) {
  const tr = useT();
  const noEffect = rule.suggestion ? tr("web.permissions.no_effect_meant", { rule: rule.suggestion }) : tr("web.permissions.no_effect_hint");
  const scopeTag = rule.locked ? tr("web.permissions.builtin") : tr(`web.permissions.scope.${rule.scope}`);
  return <li className={`permission-rule rule ${rule.effect}`} title={rule.description}>
    <Icon name={effectIcon(rule.effect)} size={13} />
    <code>{rule.text}{rule.no_effect && <small className="permission-rule-problem">{noEffect}</small>}</code>
    {rule.no_effect && <Tag tone="warning">{tr("web.permissions.no_effect")}</Tag>}
    <Tag tone={rule.scope === "project" ? "accent" : "neutral"}>{scopeTag}</Tag>
    {rule.read_only_command && <Tag tone="neutral">{tr("web.permissions.sandbox_only")}</Tag>}
    {rule.locked
      ? <span className="settings-lock" role="img" aria-label={tr("web.permissions.locked")}
        title={tr("web.permissions.locked")}><Icon name="lock" size={13} /></span>
      : <button type="button" className="icon-button"
        aria-label={tr("web.permissions.remove", { rule: rule.text })} onClick={onRemove}>
        <Icon name="x" size={12} />
      </button>}
  </li>;
}

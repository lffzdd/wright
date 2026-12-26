import { useState, type ReactNode } from "react";
import { ApiError, api } from "../../api";
import { useT } from "../../i18n";
import type { ExecutionMode, Grants } from "../../types";
import { Switch } from "../panels/capability";
import { Icon, type IconName } from "../ui/Icon";
import { SegmentedControl } from "../ui/SegmentedControl";
import { Select } from "../ui/Select";
import { EffectivePolicyFold } from "./EffectivePolicyFold";
import {
  PermissionGrants,
  ResourceOperations,
  SandboxStatusCard,
  describeGrant,
  type PolicyRuleRow,
  type RuleEffect,
} from "./PermissionGrants";
import { PermissionGrantManualAdd } from "./PermissionGrantManualAdd";

export { PermissionGrantManualAdd, PermissionGrants, ResourceOperations, SandboxStatusCard, describeGrant };
export type { PolicyRuleRow };

const MODES = ["default", "acceptEdits", "auto", "bypass"] as const;

type Decision = "allow" | "ask" | "deny";

function modeIcon(mode: string): IconName {
  if (mode === "bypass") return "shieldCheck";
  if (mode === "acceptEdits") return "edit";
  if (mode === "auto") return "eye";
  if (mode === "plan") return "compass";
  return "shield";
}

function sandboxNetworkGrants(grants: Grants | null) {
  return (grants?.grants ?? []).filter((grant) => grant.resource_kind === "sandbox_network");
}

function collectPolicyRules(grants: Grants | null): PolicyRuleRow[] {
  const entries = (grants?.effective_policy ?? [])
    .flatMap((policy) => policy.rules)
    .filter((rule) => rule.effect === "ask" || rule.effect === "deny")
    .map((rule): [string, PolicyRuleRow] => [
      `${rule.effect}:${rule.scope}:${rule.target}`,
      {
        effect: rule.effect as RuleEffect,
        scope: rule.scope,
        target: rule.target,
        description: rule.description,
        conditional: rule.conditional,
        id: typeof rule.rule.id === "string" ? rule.rule.id : "",
        locked: Boolean(rule.locked || rule.rule.source === "builtin"),
      },
    ]);
  return [...new Map(entries).values()];
}

/**
 * The Permissions tab puts live controls first, followed by the decision log,
 * session/project rules (linking global rules to Settings), and a collapsed
 * effective-policy drawer for workspace boundaries and audit detail.
 */
export function PermissionsPanel({
  sessionId, grants, update, interactionMode, permissionMode,
  executionMode = "sandbox", executionBusy = false, activity, onPermissionSettings,
}: {
  sessionId: string;
  grants: Grants | null;
  update: (value: Grants) => void;
  interactionMode: string;
  permissionMode: string;
  executionMode?: ExecutionMode;
  executionBusy?: boolean;
  activity?: ReactNode;
  onPermissionSettings?: () => void;
}) {
  const tr = useT();
  const [saving, setSaving] = useState("");
  const [error, setError] = useState("");
  const readOnly = interactionMode !== "agent";
  const execution = grants?.execution_mode ?? executionMode;
  const mode = grants?.permission_mode ?? permissionMode ?? "default";
  const setMode = async (next: string) => {
    if (next === mode || saving) return;
    setSaving(next); setError("");
    try {
      await api.policy(sessionId, { permission_mode: next });
      update(await api.grants(sessionId));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally { setSaving(""); }
  };
  const setExecution = async (next: ExecutionMode) => {
    if (next === execution || saving) return;
    setSaving("execution"); setError("");
    try {
      await api.policy(sessionId, { execution_mode: next });
      update(await api.grants(sessionId));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally { setSaving(""); }
  };
  const sandbox = grants?.sandbox;
  const sandboxSummary = sandbox ? `${sandbox.provider} · ${tr(`web.sandbox.${sandbox.state}`)}` : "";
  const executionChoices = (["sandbox", "host"] as const).map((item) => ({
    value: item,
    label: tr(`web.execution_short.${item}`),
    title: item === "sandbox" && sandboxSummary
      ? `${tr("web.execution.sandbox")} (${sandboxSummary})`
      : tr(`web.execution.${item}`),
    ariaLabel: tr(`web.execution.${item}`),
  }));
  const networkGrants = sandboxNetworkGrants(grants);
  const sessionNetwork = networkGrants.find((grant) => grant.lifetime === "session");
  const networkBlocked = execution === "sandbox" && grants?.sandbox_network_policy === "deny";
  const networkAutomatic = execution === "host" || (grants?.sandbox_network_policy === "allow"
    && grants.sandbox_egress_mode === "proxy");
  let networkDecision: Decision = "ask";
  if (readOnly || networkBlocked) networkDecision = "deny";
  else if (networkAutomatic || networkGrants.length) networkDecision = "allow";
  const networkToggle = Boolean(grants) && !readOnly && !networkBlocked && !networkAutomatic
    && execution === "sandbox" && (!networkGrants.length || Boolean(sessionNetwork));
  const toggleNetwork = async () => {
    if (!grants || !networkToggle || saving) return;
    setSaving("network"); setError("");
    try {
      if (sessionNetwork) {
        update(await api.revokeGrant(sessionId, sessionNetwork.id, sessionNetwork.source, grants.version));
      } else {
        update(await api.addGrant(sessionId, { kind: "sandbox_network" }, "session", grants.version));
      }
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 409) {
        setError(tr("web.permission_conflict"));
        if (caught.latest) update(caught.latest);
        else await api.grants(sessionId).then(update).catch(() => undefined);
      } else {
        setError(caught instanceof Error ? caught.message : String(caught));
      }
    } finally { setSaving(""); }
  };
  const sandboxNeedsAttention = Boolean(
    sandbox && execution !== "host" && (!sandbox.available || sandbox.state !== "ready"),
  );
  const readyWinSandbox = Boolean(
    sandbox && execution !== "host" && sandbox.platform === "win32" && sandbox.available && sandbox.state === "ready",
  );
  let networkNotice = "";
  if (execution === "host") networkNotice = tr("web.execution.host_network");
  else if (networkGrants.length && !sessionNetwork) networkNotice = tr("web.glance.network_saved");
  const networkHint = networkToggle ? tr("web.glance.network_enable_hint") : undefined;
  const policyRules = collectPolicyRules(grants);
  const modeHelp = tr(mode === "bypass" && execution === "host" ? "web.execution.host_bypass" : `web.perm_help.${mode}`);
  const explained = mode === "bypass" || mode === "auto";
  const hasNotices = explained || Boolean(networkNotice) || readOnly || Boolean(error) || sandboxNeedsAttention;
  return <div className="permissions-panel">
    <section className="perm-section perm-execution pm-card">
      <div className="pm-row"><Icon name={modeIcon(mode)} size={14} />
        <span className="pm-l">{tr("web.permission_mode")}</span>
        <Select className="pm-v" value={mode} ariaLabel={tr("web.permission_mode")} disabled={readOnly || Boolean(saving)}
          options={[...new Set([...MODES, mode])].map((item) => ({
            value: item, label: tr(`web.perm_short.${item}`), hint: tr(`web.perm_help.${item}`),
          }))} onChange={(item) => void setMode(item)} />
      </div>
      <div className="pm-row"><Icon name="terminal" size={14} />
        <span className="pm-l">{tr("web.execution_mode")}</span>
        <SegmentedControl className="perm-execution-segment pm-v" value={execution} ariaLabel={tr("web.execution_mode")}
          disabled={executionBusy || Boolean(saving)} options={executionChoices}
          onChange={(next) => void setExecution(next)} />
      </div>
      <div className="pm-row" title={networkHint}>
        <Icon name="globe" size={14} />
        <span className="pm-l">{tr("web.glance.network")}</span>
        <span className="pm-v">{tr(`web.glance.decision.${networkDecision}`)}</span>
        {networkToggle && <Switch compact checked={networkDecision === "allow"} disabled={Boolean(saving)}
          label={tr("web.glance.network")} onChange={() => void toggleNetwork()}
          title={tr(sessionNetwork ? "web.glance.network_toggle_off" : "web.glance.network_toggle_on")} />}
      </div>
    </section>
    {hasNotices && <div className="pm-notices">
      {explained && <p className="hint perm-mode-help">{modeHelp}</p>}
      {networkNotice && <p className="hint pm-notice">{networkNotice}</p>}
      {readOnly && <p className="hint pm-notice">{tr("web.perm_locked", { mode: tr(`web.mode.${interactionMode}`) })}</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
      {grants && sandboxNeedsAttention && <SandboxStatusCard sessionId={sessionId} grants={grants} update={update} />}
    </div>}
    {activity}
    {onPermissionSettings && !grants && <button type="button" className="lnk perm-settings-link"
      onClick={onPermissionSettings}>{tr("web.permissions.open_settings")}</button>}
    {grants && <PermissionGrants sessionId={sessionId} grants={grants} update={update}
      includeManualAdd showSandbox={false} policyRules={policyRules}
      onOpenGlobalRules={onPermissionSettings} />}
    <EffectivePolicyFold grants={grants} execution={execution} readOnly={readOnly}
      sandboxCard={grants && readyWinSandbox
        ? <SandboxStatusCard sessionId={sessionId} grants={grants} update={update} />
        : undefined} />
  </div>;
}

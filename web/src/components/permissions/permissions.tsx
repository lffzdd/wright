import { Icon, type IconName } from "../ui/Icon";
import { useEffect, useState, type ReactNode } from "react";
import { ApiError, api } from "../../api";
import { t, useT } from "../../i18n";
import type { ExecutionMode, Grants, PermissionResource } from "../../types";
import { Switch } from "../panels/capability";
import { confirmDialog } from "../ui/dialogs";
import { Select } from "../ui/Select";
import { SegmentedControl } from "../ui/SegmentedControl";
import { commandArguments, commandRuleDetails, commandRuleLabel, networkRuleLabel } from "./permission-resource";
import { useGrantMutate } from "./useGrantMutate";
import { PolicyAuditDetail } from "./policyAuditDetail";
import { PermissionGrantManualAdd } from "./PermissionGrantManualAdd";

export { PermissionGrantManualAdd };

export function ResourceOperations({ kind, operations, tool }: { kind: string; operations: string[]; tool?: string }) {
  const tr = useT();
  return <><span>{tr(`web.grant_kind.${kind}`)}{operations.length > 0 && ` · ${operations.map((operation) => tr(`web.operation.${operation}`)).join(", ")}`}</span>
    {tool && tool !== "*" && (kind === "file" || kind === "directory") && <small>{tr("web.tool_restriction", { tool })}</small>}</>;
}

const programName = (path: string) => path.split(/[\\/]/).filter(Boolean).pop() || path;

type Grant = Grants["grants"][number];
type RuleEffect = "allow" | "ask" | "deny";
/** A configured ask/deny rule. User and project rows can be removed unless they are built-in. */
export type PolicyRuleRow = { effect: RuleEffect; scope: string; target: string; description: string; conditional: boolean; id: string; locked: boolean };

/**
 * A saved grant as a short pattern, programs named rather than pathed. The
 * full sentence stays in the row's tooltip. Kinds without a natural pattern
 * keep their sentence and are not set in monospace.
 */
function grantPattern(grant: Grant): { text: string; mono: boolean } {
  const resource: PermissionResource = grant.resource ?? grant;
  if (grant.resource_kind === "command") {
    const argv = resource.argv ?? [];
    if (resource.programs?.length) return { text: `${resource.programs.map(programName).join(", ")} *`, mono: true };
    if (resource.command_match === "executable") return { text: `${programName(argv[0] || grant.target)} *`, mono: true };
    return { text: argv.length ? `${commandArguments([programName(argv[0]), ...argv.slice(1)])} *` : `${programName(grant.target)} *`, mono: true };
  }
  if (grant.resource_kind === "shell") return { text: grant.target, mono: true };
  if (grant.resource_kind === "directory") return { text: grant.recursive ? `${grant.target.replace(/[\\/]+$/, "")}/**` : grant.target, mono: true };
  if (grant.resource_kind === "file") return { text: grant.target, mono: true };
  if (grant.resource_kind === "network") {
    if (resource.tool_name === "*") return { text: grant.target, mono: true };
    return { text: `${((resource.methods ?? grant.http_methods) ?? ["GET"]).join(",")} ${grant.target}`, mono: true };
  }
  if (grant.resource_kind === "tool") return { text: grant.tool || grant.target, mono: true };
  return { text: describeGrant(grant), mono: false };
}

/** What a grant covers besides its pattern: where it applies, and which operations. */
function grantDetail(grant: Grant): string {
  const parts = [t(`web.grant_group.${grant.lifetime}`)];
  if (grant.resource_kind === "directory" || grant.resource_kind === "file" || grant.resource_kind === "tool") {
    parts.push(grant.operations.map((operation) => t(`web.operation.${operation}`)).join(", "));
  }
  if (grant.tool && grant.tool !== "*" && grant.resource_kind !== "tool" && grant.resource_kind !== "command" && grant.resource_kind !== "shell") parts.push(t("web.tool_restriction", { tool: grant.tool }));
  return parts.filter(Boolean).join(" · ");
}

/** Everything the short row leaves out, for its tooltip. */
function grantTitle(grant: Grant): string {
  const parts = [describeGrant(grant)];
  if (grant.resource_kind === "command") parts.push(commandRuleDetails(grant.resource ?? grant));
  if (grant.resource_kind === "shell" && grant.cwd) parts.push(t("web.approval.in_folder", { path: grant.cwd }));
  if (grant.resource_kind === "command" || grant.resource_kind === "shell") parts.push(t((grant.resource?.execution_mode ?? "sandbox") === "host" ? "web.execution.host_boundary" : "web.approval.sandbox_boundary"));
  if (grant.lifetime === "user") parts.push(t("web.cross_project"));
  return parts.join(" · ");
}

const GRANT_LIFETIMES = ["session", "project", "user"] as const;

type RuleAction = { label: string; busy: boolean; run: () => void };

function ruleIcon(effect: RuleEffect): IconName {
  if (effect === "allow") return "shieldCheck";
  if (effect === "deny") return "x";
  return "shield";
}

function modeIcon(mode: string): IconName {
  if (mode === "bypass") return "shieldCheck";
  if (mode === "acceptEdits") return "zap";
  if (mode === "plan") return "compass";
  return "shield";
}

function RuleRow({ effect, pattern, mono, detail, title, revoke, promote }: {
  effect: RuleEffect; pattern: string; mono: boolean; detail: string; title?: string;
  revoke?: RuleAction; promote?: RuleAction;
}) {
  const tr = useT();
  return <li className={`rule-row rule ${effect}`} title={title}>
    <Icon name={ruleIcon(effect)} size={13} />
    <span className="rule-row-body">
      <span className={`rule-row-pattern${mono ? " mono" : ""}`}>{pattern}</span>
      {detail ? <small>{detail}</small> : null}
    </span>
    <span className="rule-row-effect">{tr(`web.rule_effect.${effect}`)}</span>
    {promote && <button type="button" className="icon-button icon-btn sm rule-row-revoke"
      disabled={promote.busy} aria-label={promote.label} title={promote.label} onClick={promote.run}>
      <Icon name="up" size={12} />
    </button>}
    {revoke ? <button type="button" className="icon-button icon-btn sm rule-row-revoke" disabled={revoke.busy} aria-label={revoke.label} title={tr("web.revoke")} onClick={revoke.run}><Icon name="x" size={12} /></button> : <span className="rule-row-revoke-space" aria-hidden="true" />}
  </li>;
}

/** Which OS sandbox runs Shell, and whether it is ready; Windows can set it up from here. */
export function SandboxStatusCard({ sessionId, grants, update }: { sessionId: string; grants: Grants; update: (value: Grants) => void }) {
  const tr = useT();
  const sandbox = grants.sandbox;
  const { mutate, busy, error, notice } = useGrantMutate(sessionId, update);
  if (!sandbox || grants.execution_mode === "host") return null;
  return <article className="policy-card sandbox-card">
    {error && <p className="form-error" role="alert">{error}</p>}
    {notice && <p className="hint" role="status">{notice}</p>}
    <strong>{tr("web.sandbox")}: {sandbox.provider}</strong>
    <p role="status">{tr(`web.sandbox.${sandbox.state}`)}</p>
    {sandbox.detail && <small>{sandbox.detail}</small>}
    {sandbox.platform === "win32" && sandbox.state !== "initializing" && <div className="interaction-actions">
      {!sandbox.available && <button className="button" disabled={busy} onClick={() => mutate(async () => { await api.sandbox(sessionId, "setup"); return api.grants(sessionId); }, "web.sandbox.requested")}>{tr("web.sandbox.initialize")}</button>}
      {sandbox.state !== "setup_required" && <button className="text-button" disabled={busy} onClick={() => mutate(async () => { await api.sandbox(sessionId, "cleanup"); return api.grants(sessionId); }, "web.sandbox.cleaned")}>{tr("web.sandbox.cleanup")}</button>}
    </div>}
  </article>;
}

export function PermissionGrants({
  sessionId, grants, update, includeManualAdd = false, showSandbox = true, policyRules = [], onOpenGlobalRules,
}: {
  sessionId: string;
  grants: Grants;
  update: (value: Grants) => void;
  includeManualAdd?: boolean;
  showSandbox?: boolean;
  policyRules?: PolicyRuleRow[];
  onOpenGlobalRules?: () => void;
}) {
  const tr = useT();
  const sandbox = grants.sandbox;
  const { mutate, busy, error, notice, revision, changing } = useGrantMutate(sessionId, update);
  const [promotion, setPromotion] = useState("");
  const promote = async (grant: Grant) => {
    const confirmed = await confirmDialog({
      title: tr("web.permissions.promote_confirm"), message: grantTitle(grant), danger: true,
    });
    if (!confirmed) return;
    await mutate(async () => {
      const result = await api.moveGrant(sessionId, grant.id, "promote", grants.version);
      setPromotion(result.promotion ?? "");
      return result;
    }, "web.permissions.promoted");
  };
  const undoPromotion = async () => {
    const result = await mutate(
      () => api.moveGrant(sessionId, promotion, "undo-promotion", grants.version), "web.permissions.promotion_undone",
    );
    if (result) setPromotion("");
  };
  useEffect(() => {
    let cancelled = false;
    const interval = window.setInterval(() => {
      if (changing.current) return;
      const baseline = revision.current;
      api.grants(sessionId).then((value) => { if (!cancelled && baseline === revision.current) update(value); }).catch(() => undefined);
    }, sandbox?.state === "initializing" ? 1500 : 5000);
    return () => { cancelled = true; window.clearInterval(interval); };
  }, [sandbox?.state, sessionId, update, revision, changing]);
  const grantItems = grants.grants ?? [];
  // Saved grants first (narrowest lifetime first), then the policy's ask and deny rules.
  const ordered = GRANT_LIFETIMES.flatMap((lifetime) => grantItems.filter((grant) => grant.lifetime === lifetime));
  const asks = policyRules.filter((rule) => rule.effect === "ask");
  const denies = policyRules.filter((rule) => rule.effect === "deny");
  const total = ordered.length + asks.length + denies.length;
  const policyRow = (rule: PolicyRuleRow) => {
    const removable = Boolean(rule.id) && !rule.locked && (rule.scope === "user" || rule.scope === "project");
    return <RuleRow key={`${rule.effect}:${rule.scope}:${rule.target}`} effect={rule.effect} pattern={rule.target} mono
      detail={[rule.locked ? tr("web.policy_builtin") : tr(`web.grant_group.${rule.scope}`), rule.conditional && !rule.locked ? tr("web.policy_conditional") : ""].filter(Boolean).join(" · ")} title={rule.description || undefined}
      revoke={removable ? { label: tr("web.revoke_rule", { target: rule.target }), busy, run: () => void mutate(() => api.revokeGrant(sessionId, rule.id, rule.scope, grants.version), "web.grant_revoked") } : undefined} />;
  };
  return <section className="perm-section permission-manager">
    {error && <p className="form-error" role="alert">{error}</p>}
    {notice && <p className="hint" role="status">{notice}</p>}
    {promotion && <button type="button" className="text-button" disabled={busy} onClick={() => void undoPromotion()}>
      {tr("web.permissions.undo_promotion")}
    </button>}
    {showSandbox && <SandboxStatusCard sessionId={sessionId} grants={grants} update={update} />}
    <div className="section-label sec-title pm-sec">
      <span>{tr("web.permissions.session_rules")}</span>
      {onOpenGlobalRules ? (
        <button type="button" className="lnk" onClick={onOpenGlobalRules}>
          {tr("web.permissions.global_rules_link", {
            count: (grants.grants ?? []).filter((g) => g.lifetime === "user").length,
          })}
          <Icon name="chevron" size={11} />
        </button>
      ) : <span className="section-count">{total}</span>}
    </div>
    {!total && <p className="empty-small">{tr("web.no_saved_grants")}</p>}
    {total > 0 && <ul className="rule-list rules">
      {ordered.map((grant) => {
        const pattern = grantPattern(grant);
        return <RuleRow key={`${grant.source}:${grant.id}`} effect="allow" pattern={pattern.text} mono={pattern.mono} detail={grantDetail(grant)} title={grantTitle(grant)}
          promote={grant.lifetime === "session" && grant.resource_kind !== "shell"
            ? { label: tr("web.permissions.promote"), busy, run: () => void promote(grant) } : undefined}
          revoke={{ label: tr("web.revoke_target", { target: grant.target }), busy, run: () => void mutate(() => api.revokeGrant(sessionId, grant.id, grant.source, grants.version), "web.grant_revoked") }} />;
      })}
      {asks.map(policyRow)}
      {denies.map(policyRow)}
    </ul>}
    {includeManualAdd ? <PermissionGrantManualAdd sessionId={sessionId} grants={grants} update={update} /> : null}
  </section>;
}

const MODES = ["default", "acceptEdits", "bypass"] as const;

type Decision = "allow" | "ask" | "deny";

function decisionOf(grants: Grants | null, operation: "file_read" | "file_write" | "shell", where: "in_scope" | "outside_scope"): Decision | null {
  const policy = grants?.effective_policy?.find((item) => item.operation === operation);
  const value = policy?.defaults?.[where]?.decision;
  return value === "allow" || value === "ask" || value === "deny" ? value : null;
}

function sandboxNetworkGrants(grants: Grants | null) {
  return (grants?.grants ?? []).filter((grant) => grant.resource_kind === "sandbox_network");
}

/**
 * The Permissions tab answers three questions in this order: what happens
 * without asking, which rules I saved, and what is always blocked. The full
 * decision matrix stays available, folded, for auditing.
 */
export function PermissionsPanel({ sessionId, grants, update, interactionMode, permissionMode, executionMode = "sandbox", executionBusy = false, activity, onPermissionSettings }: {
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
  const executionChoices = (["sandbox", "host"] as const).map((item) => ({
    value: item,
    label: tr(`web.execution_short.${item}`),
    title: tr(`web.execution.${item}`),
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
  const shellBoundary = tr(execution === "host" ? "web.execution.host" : "web.glance.sandboxed");
  const rows: Array<{ key: string; decision: Decision | null; note?: string }> = [
    { key: "read_inside", decision: decisionOf(grants, "file_read", "in_scope") },
    { key: "edit_inside", decision: readOnly ? "deny" : decisionOf(grants, "file_write", "in_scope") },
    { key: "shell_inside", decision: readOnly ? "deny" : decisionOf(grants, "shell", "in_scope"), note: shellBoundary },
    { key: "outside",
      decision: decisionOf(grants, "file_write", "outside_scope") ?? decisionOf(grants, "file_read", "outside_scope") },
  ];
  let networkNotice = "";
  if (execution === "host") networkNotice = tr("web.execution.host_network");
  else if (networkGrants.length && !sessionNetwork) networkNotice = tr("web.glance.network_saved");
  else if (networkToggle) networkNotice = tr("web.glance.network_enable_hint");
  // One row per rule: the same pattern can be listed under several operations.
  const policyRules = [...new Map((grants?.effective_policy ?? []).flatMap((policy) => policy.rules)
    .filter((rule) => rule.effect === "ask" || rule.effect === "deny")
    .map((rule): [string, PolicyRuleRow] => [`${rule.effect}:${rule.scope}:${rule.target}`, { effect: rule.effect as RuleEffect, scope: rule.scope, target: rule.target, description: rule.description, conditional: rule.conditional, id: typeof rule.rule.id === "string" ? rule.rule.id : "", locked: Boolean(rule.locked || rule.rule.source === "builtin") }])).values()];
  const modeHelp = tr(mode === "bypass" && execution === "host" ? "web.execution.host_bypass" : `web.perm_help.${mode}`);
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
      <div className="pm-row">
        <Icon name="globe" size={14} />
        <span className="pm-l">{tr("web.glance.network")}</span>
        <span className="pm-v">{tr(`web.glance.decision.${networkDecision}`)}</span>
        {networkToggle && <Switch compact checked={networkDecision === "allow"} disabled={Boolean(saving)}
          label={tr("web.glance.network")} onChange={() => void toggleNetwork()}
          title={tr(sessionNetwork ? "web.glance.network_toggle_off" : "web.glance.network_toggle_on")} />}
      </div>
    </section>
    {activity}
    <section className="perm-section perm-policy">
      <div className="section-label"><span>{tr("web.glance.title")}</span></div>
      <details className="perm-fold perm-execution-help">
        <summary title={tr("web.execution.switch_help")}>{tr("web.execution.help_summary")}</summary>
        <p className="hint">{tr(execution === "host" ? "web.execution.host_help" : "web.execution.sandbox_help")}</p>
      </details>
      {grants && <SandboxStatusCard sessionId={sessionId} grants={grants} update={update} />}
      {/* The table below already says what is automatic; only the broadest mode needs its extra caveats spelled out. */}
      <p className={mode === "bypass" ? "hint perm-mode-help" : "sr-only"}>{modeHelp}</p>
      {networkNotice && <p className="hint">{networkNotice}</p>}
      {readOnly && <p className="hint">{tr("web.perm_locked", { mode: tr(`web.mode.${interactionMode}`) })}</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
      <ul className="glance">
        {rows.map((row) => {
          const decision = row.decision ? tr(`web.glance.decision.${row.decision}`) : tr("web.unknown");
          return <li key={row.key} className={`glance-row ${row.decision ?? "unknown"}`}>
            <span className="glance-label">{tr(`web.glance.${row.key}`)}</span>
            <span className="glance-outcome"><span className="glance-decision">{decision}</span></span>
            {row.note && <small className="glance-note">{row.note}</small>}
          </li>;
        })}
      </ul>
    </section>
    {onPermissionSettings && !grants && <button type="button" className="text-button lnk perm-settings-link"
      onClick={onPermissionSettings}>{tr("web.permissions.open_settings")}</button>}
    {grants && <PermissionGrants sessionId={sessionId} grants={grants} update={update}
      includeManualAdd showSandbox={false} policyRules={policyRules}
      onOpenGlobalRules={onPermissionSettings} />}
    {grants && grants.effective_policy.length > 0 && <div className="perm-advanced">
      {grants.effective_policy.length > 0 && <details className="perm-fold">
        <summary>{tr("web.glance.how_decided")}</summary>
        <PolicyAuditDetail grants={grants} />
      </details>}
    </div>}
  </div>;
}

/** A saved rule as a sentence: what may happen, and where. */
export function describeGrant(grant: Grants["grants"][number]): string {
  const writes = grant.operations.includes("file_write");
  if (grant.resource_kind === "directory") return t(writes ? "web.grant_line.dir_write" : "web.grant_line.dir_read", { path: grant.target });
  if (grant.resource_kind === "file") return t(writes ? "web.grant_line.file_write" : "web.grant_line.file_read", { path: grant.target });
  if (grant.resource_kind === "shell") return t("web.grant_line.shell", { command: grant.target });
  if (grant.resource_kind === "command") return commandRuleLabel(grant.resource ?? grant, grant.target);
  if (grant.resource_kind === "sandbox_network") return t("web.grant_line.sandbox_network");
  if (grant.resource_kind === "network") return networkRuleLabel(grant.resource ?? grant, grant.target, grant.http_methods);
  if (grant.resource_kind === "tool") return t("web.grant_line.tool", { tool: grant.tool || grant.target });
  return grant.target;
}

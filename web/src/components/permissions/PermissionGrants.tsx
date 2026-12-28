import { useEffect, useState } from "react";
import { api } from "../../api";
import { t, useT } from "../../i18n";
import type { Grants, PermissionResource } from "../../types";
import { confirmDialog } from "../ui/dialogs";
import { Icon, type IconName } from "../ui/Icon";
import { PermissionGrantManualAdd } from "./PermissionGrantManualAdd";
import { commandArguments, commandRuleDetails, commandRuleLabel, networkRuleLabel } from "./permission-resource";
import { useGrantMutate } from "./useGrantMutate";

export function ResourceOperations({ kind, operations, tool }: { kind: string; operations: string[]; tool?: string }) {
  const tr = useT();
  return <>
    <span>
      {tr(`web.grant_kind.${kind}`)}
      {operations.length > 0 && ` · ${operations.map((operation) => tr(`web.operation.${operation}`)).join(", ")}`}
    </span>
    {tool && tool !== "*" && (kind === "file" || kind === "directory")
      && <small>{tr("web.tool_restriction", { tool })}</small>}
  </>;
}

const programName = (path: string) => path.split(/[\\/]/).filter(Boolean).pop() || path;

type Grant = Grants["grants"][number];
export type RuleEffect = "allow" | "ask" | "deny";
/** A configured ask/deny rule. User and project rows can be removed unless they are built-in. */
export type PolicyRuleRow = {
  effect: RuleEffect; scope: string; target: string; description: string;
  conditional: boolean; id: string; locked: boolean;
};

/**
 * A saved grant as a short pattern, programs named rather than pathed. The
 * full sentence stays in the row's tooltip. Kinds without a natural pattern
 * keep their sentence and are not set in monospace.
 */
function grantPattern(grant: Grant): { text: string; mono: boolean; isPath?: boolean } {
  const resource: PermissionResource = grant.resource ?? grant;
  if (grant.resource_kind === "command") {
    const argv = resource.argv ?? [];
    if (resource.programs?.length) return { text: `${resource.programs.map(programName).join(", ")} *`, mono: true };
    if (resource.command_match === "executable") {
      return { text: `${programName(argv[0] || grant.target)} *`, mono: true };
    }
    return {
      text: argv.length
        ? `${commandArguments([programName(argv[0]), ...argv.slice(1)])} *`
        : `${programName(grant.target)} *`,
      mono: true,
    };
  }
  if (grant.resource_kind === "shell") return { text: grant.target, mono: true };
  if (grant.resource_kind === "directory") {
    return { text: grant.recursive ? `${grant.target.replace(/[\\/]+$/, "")}/**` : grant.target, mono: true, isPath: true };
  }
  if (grant.resource_kind === "file") return { text: grant.target, mono: true, isPath: true };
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
  if (grant.tool && grant.tool !== "*"
    && grant.resource_kind !== "tool" && grant.resource_kind !== "command" && grant.resource_kind !== "shell") {
    parts.push(t("web.tool_restriction", { tool: grant.tool }));
  }
  return parts.filter(Boolean).join(" · ");
}

/** Everything the short row leaves out, for its tooltip. */
function grantTitle(grant: Grant): string {
  const parts = [describeGrant(grant)];
  if (grant.resource_kind === "command") parts.push(commandRuleDetails(grant.resource ?? grant));
  if (grant.resource_kind === "shell" && grant.cwd) parts.push(t("web.approval.in_folder", { path: grant.cwd }));
  if (grant.resource_kind === "command" || grant.resource_kind === "shell") {
    const boundary = (grant.resource?.execution_mode ?? "sandbox") === "host"
      ? "web.execution.host_boundary"
      : "web.approval.sandbox_boundary";
    parts.push(t(boundary));
  }
  if (grant.lifetime === "user") parts.push(t("web.cross_project"));
  return parts.filter(Boolean).join(" · ");
}

const GRANT_LIFETIMES = ["run", "session", "project", "user"] as const;

/** Rules of the command line hold here only, so they are listed here and not in Settings. */
const LISTED_SCOPES = ["project", "run"];

type RuleAction = { label: string; busy: boolean; run: () => void };

function ruleIcon(effect: RuleEffect): IconName {
  if (effect === "allow") return "shieldCheck";
  if (effect === "deny") return "x";
  return "shield";
}

function RuleRow({ effect, pattern, mono, isPath = false, detail, title, locked, revoke, promote }: {
  effect: RuleEffect; pattern: string; mono: boolean; isPath?: boolean; detail: string; title?: string;
  locked?: boolean; revoke?: RuleAction; promote?: RuleAction;
}) {
  const tr = useT();
  return <li className={`rule-row rule ${effect}`} title={title}>
    <Icon name={ruleIcon(effect)} size={13} />
    <span className="rule-row-body">
      <span className={`rule-row-pattern${mono ? " mono" : ""}${isPath ? " is-path" : ""}`}>{pattern}</span>
      {detail ? <small>{detail}</small> : null}
    </span>
    <span className="rule-row-effect">{tr(`web.rule_effect.${effect}`)}</span>
    {promote && <button type="button" className="icon-button sm rule-row-action"
      disabled={promote.busy} aria-label={promote.label} title={promote.label} onClick={promote.run}>
      <Icon name="up" size={12} />
    </button>}
    {revoke && <button type="button" className="icon-button sm rule-row-revoke"
      disabled={revoke.busy} aria-label={revoke.label} title={tr("web.revoke")} onClick={revoke.run}>
      <Icon name="x" size={12} />
    </button>}
    {!revoke && locked && <span className="settings-lock" aria-hidden="true">
      <Icon name="lock" size={12} />
    </span>}
  </li>;
}

/** Which OS sandbox runs Shell, and whether it is ready; Windows can set it up from here. */
export function SandboxStatusCard({ sessionId, grants, update }: {
  sessionId: string; grants: Grants; update: (value: Grants) => void;
}) {
  const tr = useT();
  const sandbox = grants.sandbox;
  const { mutate, busy, error, notice } = useGrantMutate(sessionId, update);
  if (!sandbox || grants.execution_mode === "host") return null;
  const setupSandbox = () => mutate(async () => {
    await api.sandbox(sessionId, "setup");
    return api.grants(sessionId);
  }, "web.sandbox.requested");
  const cleanupSandbox = () => mutate(async () => {
    await api.sandbox(sessionId, "cleanup");
    return api.grants(sessionId);
  }, "web.sandbox.cleaned");
  return <article className="policy-card sandbox-card">
    {error && <p className="form-error" role="alert">{error}</p>}
    {notice && <p className="hint" role="status">{notice}</p>}
    <strong>{tr("web.sandbox")}: {sandbox.provider}</strong>
    <p role="status">{tr(`web.sandbox.${sandbox.state}`)}</p>
    {sandbox.detail && <small>{sandbox.detail}</small>}
    {sandbox.platform === "win32" && sandbox.state !== "initializing" && <div className="interaction-actions">
      {!sandbox.available && <button className="button" disabled={busy} onClick={() => void setupSandbox()}>
        {tr("web.sandbox.initialize")}
      </button>}
      {sandbox.state !== "setup_required" && <button className="text-button" disabled={busy}
        onClick={() => void cleanupSandbox()}>{tr("web.sandbox.cleanup")}</button>}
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
      api.grants(sessionId).then((value) => {
        if (!cancelled && baseline === revision.current) update(value);
      }).catch(() => undefined);
    }, sandbox?.state === "initializing" ? 1500 : 5000);
    return () => { cancelled = true; window.clearInterval(interval); };
  }, [sandbox?.state, sessionId, update, revision, changing]);
  const grantItems = grants.grants ?? [];
  // When Settings is reachable, link global/built-in rules there and list session/project rules here.
  const scopedGrants = onOpenGlobalRules ? grantItems.filter((grant) => grant.lifetime !== "user") : grantItems;
  const scopedPolicy = onOpenGlobalRules
    ? policyRules.filter((rule) => !rule.locked && LISTED_SCOPES.includes(rule.scope))
    : policyRules;
  const globalCount = grantItems.filter((grant) => grant.lifetime === "user").length
    + policyRules.filter((rule) => rule.locked || !LISTED_SCOPES.includes(rule.scope)).length;
  const ordered = GRANT_LIFETIMES.flatMap((lifetime) => scopedGrants.filter((grant) => grant.lifetime === lifetime));
  const asks = scopedPolicy.filter((rule) => rule.effect === "ask");
  const denies = scopedPolicy.filter((rule) => rule.effect === "deny");
  const total = ordered.length + asks.length + denies.length;
  const policyRow = (rule: PolicyRuleRow) => {
    const removable = Boolean(rule.id) && !rule.locked && (rule.scope === "user" || rule.scope === "project");
    const detail = [
      rule.locked ? tr("web.policy_builtin") : tr(`web.grant_group.${rule.scope}`),
      rule.conditional && !rule.locked ? tr("web.policy_conditional") : "",
    ].filter(Boolean).join(" · ");
    return <RuleRow key={`${rule.effect}:${rule.scope}:${rule.target}`} effect={rule.effect} pattern={rule.target} mono
      detail={detail} title={rule.description || undefined} locked={rule.locked}
      revoke={removable ? {
        label: tr("web.revoke_rule", { target: rule.target }),
        busy,
        run: () => void mutate(
          () => api.revokeGrant(sessionId, rule.id, rule.scope, grants.version), "web.grant_revoked",
        ),
      } : undefined} />;
  };
  return <section className="perm-section permission-manager">
    {error && <p className="form-error" role="alert">{error}</p>}
    {notice && <p className="hint" role="status">{notice}</p>}
    {promotion && <button type="button" className="text-button" disabled={busy} onClick={() => void undoPromotion()}>
      {tr("web.permissions.undo_promotion")}
    </button>}
    {showSandbox && <SandboxStatusCard sessionId={sessionId} grants={grants} update={update} />}
    <div className="sec-title pm-sec">
      <span>{tr("web.permissions.session_rules")}</span>
      {onOpenGlobalRules ? (
        <button type="button" className="lnk" onClick={onOpenGlobalRules}>
          {tr("web.permissions.global_rules_link", { count: globalCount })}
          <Icon name="chevron" size={11} />
        </button>
      ) : <span className="section-count">{total}</span>}
    </div>
    {!total && <p className="rule-empty">{tr("web.no_saved_grants")}</p>}
    {total > 0 && <ul className="rule-list rules">
      {ordered.map((grant) => {
        const pattern = grantPattern(grant);
        return <RuleRow key={`${grant.source}:${grant.id}`} effect="allow" pattern={pattern.text} mono={pattern.mono}
          isPath={pattern.isPath} detail={grantDetail(grant)} title={grantTitle(grant)}
          promote={grant.lifetime === "session" && grant.resource_kind !== "shell"
            ? { label: tr("web.permissions.promote"), busy, run: () => void promote(grant) } : undefined}
          revoke={grant.lifetime === "run" ? undefined : {
            label: tr("web.revoke_target", { target: grant.target }),
            busy,
            run: () => void mutate(
              () => api.revokeGrant(sessionId, grant.id, grant.source, grants.version), "web.grant_revoked",
            ),
          }} />;
      })}
      {asks.map(policyRow)}
      {denies.map(policyRow)}
    </ul>}
    {includeManualAdd ? <PermissionGrantManualAdd sessionId={sessionId} grants={grants} update={update} /> : null}
  </section>;
}

/** A saved rule as a sentence: what may happen, and where. */
export function describeGrant(grant: Grants["grants"][number]): string {
  const writes = grant.operations.includes("file_write");
  if (grant.resource_kind === "directory") return t(writes ? "web.grant_line.dir_write" : "web.grant_line.dir_read", { path: grant.target });
  if (grant.resource_kind === "file") return t(writes ? "web.grant_line.file_write" : "web.grant_line.file_read", { path: grant.target });
  if (grant.resource_kind === "shell") return t("web.grant_line.shell", { command: grant.target });
  if (grant.resource_kind === "command") return commandRuleLabel(grant.resource ?? grant, grant.target);
  if (grant.resource_kind === "sandbox_network") return t("web.grant_line.sandbox_network");
  if (grant.resource_kind === "website") return t("web.grant_line.website", { site: grant.target });
  if (grant.resource_kind === "network") return networkRuleLabel(grant.resource ?? grant, grant.target, grant.http_methods);
  if (grant.resource_kind === "publication") {
    return t(grant.tool === "git_push" ? "web.grant_line.push" : "web.grant_line.pull_request", { target: grant.target });
  }
  if (grant.resource_kind === "tool") return t("web.grant_line.tool", { tool: grant.tool || grant.target });
  return grant.target;
}

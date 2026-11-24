import type { ReactNode } from "react";
import { useT } from "../../i18n";
import type { ExecutionMode, Grants } from "../../types";
import { PolicyAuditDetail } from "./policyAuditDetail";

type Decision = "allow" | "ask" | "deny";

function decisionOf(
  grants: Grants | null,
  operation: "file_read" | "file_write" | "shell",
  where: "in_scope" | "outside_scope",
): Decision | null {
  const policy = grants?.effective_policy?.find((item) => item.operation === operation);
  const value = policy?.defaults?.[where]?.decision;
  return value === "allow" || value === "ask" || value === "deny" ? value : null;
}

/**
 * Collapsible summary of workspace-boundary defaults, execution scope note,
 * optional ready-sandbox controls, and the full audit breakdown.
 */
export function EffectivePolicyFold({
  grants,
  execution,
  readOnly,
  sandboxCard,
}: {
  grants: Grants | null;
  execution: ExecutionMode;
  readOnly: boolean;
  sandboxCard?: ReactNode;
}) {
  const tr = useT();
  const shellBoundary = tr(execution === "host" ? "web.execution.host" : "web.glance.sandboxed");
  const rows: Array<{ key: string; decision: Decision | null; note?: string }> = [
    { key: "read_inside", decision: decisionOf(grants, "file_read", "in_scope") },
    { key: "edit_inside", decision: readOnly ? "deny" : decisionOf(grants, "file_write", "in_scope") },
    { key: "shell_inside", decision: readOnly ? "deny" : decisionOf(grants, "shell", "in_scope"), note: shellBoundary },
    {
      key: "outside",
      decision: decisionOf(grants, "file_write", "outside_scope") ?? decisionOf(grants, "file_read", "outside_scope"),
    },
  ];
  return <details className="perm-fold perm-effective-fold">
    <summary>{tr("web.permissions.effective_policy")}</summary>
    <div className="perm-effective-body">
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
      <p className="hint perm-scope-note">
        {tr(execution === "host" ? "web.execution.host_help" : "web.execution.sandbox_help")}
      </p>
      {sandboxCard}
      {grants && grants.effective_policy.length > 0 && <details className="perm-fold">
        <summary>{tr("web.glance.how_decided")}</summary>
        <PolicyAuditDetail grants={grants} />
      </details>}
    </div>
  </details>;
}

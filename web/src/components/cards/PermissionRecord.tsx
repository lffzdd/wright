import { ShieldCheck, X } from "@phosphor-icons/react";
import { present, useT } from "../../i18n";
import type { ApprovalDecision, Interaction, PermissionAudit } from "../../types";

/** How a call was decided, when that is worth saying: the person answered, or it was refused without asking. */
export type Approval = ApprovalDecision | "auto_deny" | "reviewed";

const LABEL: Record<Approval, string> = {
  allow: "web.perm_done.allow",
  session: "web.perm_done.session",
  always: "web.perm_done.always",
  deny: "web.perm_done.deny",
  abort: "web.perm_done.cancel",
  auto_deny: "web.perm_done.auto_deny",
  reviewed: "web.perm_done.reviewed",
};

type Refusal = { decision?: unknown; reason?: string; reason_code?: string; reason_params?: Record<string, string> };

/** What a refused call's result says about the refusal, or undefined for any other call. */
export function refusalOf(phase: string | undefined, data: unknown): Refusal | undefined {
  if (phase !== "failed" || !data || typeof data !== "object") return undefined;
  const permission = (data as { permission?: Refusal }).permission;
  return permission?.decision === "deny" ? permission : undefined;
}

/** Calls a rule, a mode or the sandbox let through say nothing: only the person's own answers and refusals do. */
export function approvalOf(
  audit: PermissionAudit | undefined, stamped: ApprovalDecision | undefined, refused: boolean,
): Approval | undefined {
  if (refused) return !audit || audit.source === "approval" ? "deny" : "auto_deny";
  if (audit?.source === "auto_review" && audit.decision === "allow") return "reviewed";
  if (audit?.source !== "approval") return stamped;
  // Not allowed and not refused: the question was withdrawn before anyone answered it.
  if (audit.decision !== "allow") return "abort";
  if (audit.remembered) return audit.session_only ? "session" : "always";
  return stamped === "session" || stamped === "always" ? stamped : "allow";
}

const isRefusal = (approval: Approval) => approval === "deny" || approval === "auto_deny";

/** What the reviewer of auto mode said about a call, or nothing. */
export function reviewReason(audit: PermissionAudit | undefined): string {
  const review = audit?.review;
  return review ? present(review.code, review.params, review.reason ?? "") : "";
}

/** The decision on a call's own card. */
export function ApprovalTag({ approval, audit }: { approval?: Approval; audit?: PermissionAudit }) {
  const tr = useT();
  if (!approval) return null;
  let tone = "ok";
  if (isRefusal(approval)) tone = "deny";
  else if (approval === "abort") tone = "muted";
  return <span className="approval-tag" data-tone={tone} title={reviewReason(audit) || undefined}>
    {tone === "ok" ? <ShieldCheck size={12} aria-hidden="true" /> : <X size={12} aria-hidden="true" />}
    {tr(LABEL[approval])}
  </span>;
}

/** A refused call in full: that it did not run and why, then what it would have run. */
export function RefusedCall({ refusal, byPerson, args }: {
  refusal: Refusal; byPerson: boolean; args?: Record<string, unknown>;
}) {
  const tr = useT();
  const reason = present(refusal.reason_code, refusal.reason_params, refusal.reason ?? "");
  return <div className="refused-call">
    <p>{byPerson ? tr("web.perm_done.by_you") : tr("web.perm_done.not_run", { reason })}</p>
    <dl className="so-fields">
      {Object.entries(args ?? {}).map(([key, value]) => <div key={key} className="so-field">
        <dt>{key}</dt><dd>{typeof value === "string" ? value : JSON.stringify(value)}</dd>
      </div>)}
    </dl>
  </div>;
}

export function permissionTarget(interaction: Interaction): string {
  return interaction.command || interaction.subject || interaction.http_target || interaction.targets?.[0] || interaction.tool_name || "";
}

/** Compact record of an answer that belongs to no call's card. Deny is red; the rest is a green shield. */
export function PermissionDoneLine({ command, decision, enter }: {
  command: string;
  decision: ApprovalDecision;
  enter?: boolean;
}) {
  const tr = useT();
  const denied = decision === "deny" || decision === "abort";
  return <div className={`tl-indent${enter ? " enter" : ""}`}>
    <div className={`perm-done${denied ? " deny" : ""}`}>
      {denied ? <X size={14} aria-hidden="true" /> : <ShieldCheck size={14} aria-hidden="true" />}
      <span className="perm-done-label">{tr(LABEL[decision])} ·</span>
      <code className="mono perm-done-target" title={command}>{command}</code>
    </div>
  </div>;
}

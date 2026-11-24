import { Icon, type IconName } from "../ui/Icon";
import { useState } from "react";
import { useT } from "../../i18n";
import type { TimelineItem, ViewState } from "../../types";
import { permissionTarget } from "../cards/PermissionRecord";
import { Switch } from "../panels/capability";
import { SegmentedControl } from "../ui/SegmentedControl";
import { PermissionApproval } from "./approval";

type Decision = "pending" | "allow" | "always" | "deny" | "abort" | "rule" | "readonly" | "auto";
type Filter = "all" | "asked" | "denied";
type DecisionRow = {
  id: string; tool: string; target: string; decision: Decision; rule?: string; timestamp?: number; asked?: boolean;
};
type Audit = { decision?: string; source?: string; reason_code?: string; decided_at?: number; read_only?: boolean };

const ICONS: Record<Decision, IconName> = {
  pending: "clock", allow: "check", always: "check", deny: "x", abort: "x",
  rule: "shieldCheck", readonly: "eye", auto: "shieldCheck",
};
const TONES: Record<Decision, string> = {
  allow: "user", always: "user", deny: "deny", abort: "muted",
  rule: "ok", readonly: "muted", auto: "ok", pending: "wait",
};
const FILTERS: Filter[] = ["all", "asked", "denied"];

function decision(item: TimelineItem): DecisionRow | undefined {
  if (item.kind === "approval" && item.decision && item.interaction) {
    return { id: item.id, tool: item.interaction.tool_name ?? "", target: permissionTarget(item.interaction), decision: item.decision };
  }
  if (item.kind !== "tool" && item.kind !== "shell" && item.kind !== "edit") return;
  const data = item.result?.data;
  const payload = data && typeof data === "object" ? data : item.result;
  const permission = (payload as {
    permission?: { decision?: string; auto?: boolean; rule?: string };
  } | undefined)?.permission;
  const target = ["command", "path", "file", "file_path", "url"].map((key) => item.arguments?.[key]).find((value) => typeof value === "string");
  const row = { id: item.id, tool: item.name ?? "", target: typeof target === "string" ? target : "" };
  const audit = item.result?.permission_audit as Audit | undefined;
  if (audit?.decision) {
    const asked = audit.source === "approval";
    let outcome: Decision = "auto";
    if (audit.decision !== "allow") outcome = "deny";
    else if (asked) outcome = "allow";
    else if (audit.source === "rule_config") outcome = "rule";
    else if (audit.read_only) outcome = "readonly";
    return { ...row, decision: outcome, timestamp: audit.decided_at, asked, rule: permission?.rule };
  }
  if (permission?.decision === "deny") return { ...row, decision: "deny" };
  if (permission?.auto && permission.rule) return { ...row, decision: "rule", rule: permission.rule };
}

export function InspectorPermissionActivity({ state, sessionId, respond }: {
  state: ViewState;
  sessionId: string;
  respond?: (id: string, answer: unknown) => Promise<boolean>;
}) {
  const tr = useT();
  const [filter, setFilter] = useState<Filter>("all");
  const [showReads, setShowReads] = useState(false);
  const pending = state.pending_interactions.filter((item) => item.kind === "permission");
  const timeline = state.timeline ?? [];
  const approvalIds = new Set(timeline.filter((item) => item.kind === "approval").map((item) => item.id));
  const recorded = timeline.flatMap((item) => {
    if (item.kind !== "approval" && approvalIds.has(item.call_id ?? item.id)) return [];
    const row = decision(item);
    return row ? [row] : [];
  }).reverse();
  const waiting: DecisionRow[] = pending.map((item) => ({
    id: item.request_id, tool: item.tool_name ?? "", target: permissionTarget(item), decision: "pending",
  }));
  const allEntries = [...waiting, ...recorded];
  const totalCalls = allEntries.length;
  const askedCount = allEntries.filter((r) => r.asked || ["pending", "allow", "always"].includes(r.decision)).length;
  const deniedCount = allEntries.filter((r) => r.decision === "deny" || r.decision === "abort").length;
  const readOnlyCount = allEntries.filter((r) => r.decision === "readonly").length;

  const rows = allEntries.filter((row) => {
    if (!showReads && row.decision === "readonly") return false;
    if (filter === "asked") return row.asked || ["pending", "allow", "always", "abort"].includes(row.decision);
    if (filter === "denied") return row.decision === "deny";
    return true;
  });
  return <div className="permission-activity">
    {respond && pending.map((item) => <PermissionApproval compact key={item.request_id} sessionId={sessionId}
      interaction={item} root={state.session.execution_root} respond={respond} />)}
    <section className="permission-log">
      <div className="sec-title pm-sec">
        <span>{tr("web.permissions.log")}</span>
        {totalCalls > 0 && <span className="sec-meta">{tr("web.permissions.log_summary", {
          total: totalCalls,
          asked: askedCount,
          denied: deniedCount,
        })}</span>}
      </div>
      <div className="pm-filter">
        <SegmentedControl ariaLabel={tr("web.permissions.log")} value={filter} onChange={setFilter}
          options={FILTERS.map((value) => ({ value, label: tr(`web.permissions.log.${value}`) }))} />
        <label className="pm-ro">
          <Switch compact label={tr("web.permissions.log.show_reads")} checked={showReads} onChange={setShowReads} />
          {tr("web.permissions.log.show_reads")} {readOnlyCount}
        </label>
      </div>
      {rows.length === 0 ? <p className="rule-empty">{tr("web.permissions.log.empty")}</p> : <ul className="plog">
        {rows.map((row) => {
          return <li key={row.id} className={`pl ${row.decision} ${TONES[row.decision]}`}>
            <span className="pl-ic"><Icon name={ICONS[row.decision]} size={12} strokeWidth={2.2} /></span>
            <div className="pl-main">
              <div className="pl-top"><span className="pl-tool">{row.tool}</span>
                {row.target && <code className="pl-target" title={row.target}>{row.target}</code>}
              </div>
              <div className="pl-why">
                {tr(`web.permissions.log.${row.decision}`)}
                {row.rule && <> · <code>{row.rule}</code></>}
              </div>
            </div>
            {row.timestamp && <span className="pl-time">
              {new Date(row.timestamp * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
            </span>}
          </li>;
        })}
      </ul>}
    </section>
  </div>;
}

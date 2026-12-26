import { Icon, type IconName } from "../ui/Icon";
import { useMemo, useState } from "react";
import { getLocale, useT } from "../../i18n";
import type { ApprovalDecision, Interaction, PermissionAudit, TimelineItem, ViewState } from "../../types";
import { permissionTarget, reviewReason } from "../cards/PermissionRecord";
import { shownTool } from "../cards/toolKinds";
import { subagentCard, subagentIndex, type SubagentInfo } from "../timeline/subagentIndex";
import { Switch } from "../panels/capability";
import { SegmentedControl } from "../ui/SegmentedControl";
import { PermissionApproval } from "./approval";

type Decision = "pending" | "allow" | "always" | "deny" | "abort" | "rule" | "readonly" | "auto" | "reviewed";
type Filter = "all" | "asked" | "denied";
type DecisionRow = {
  id: string; tool: string; target: string; decision: Decision; rule?: string; timestamp?: number; asked?: boolean;
  /** What the reviewer of auto mode said. */
  reason?: string;
  /** The tool call it decided, once known. */
  callId?: string;
  /** The subagent that asked: its call is a step in that subagent's card, not in the conversation. */
  agentTaskId?: string;
};
type ShowCall = (callId: string, agentTaskId?: string) => void;

const ICONS: Record<Decision, IconName> = {
  pending: "clock", allow: "check", always: "check", deny: "x", abort: "x",
  rule: "shieldCheck", readonly: "eye", auto: "shieldCheck", reviewed: "shieldCheck",
};
const TONES: Record<Decision, string> = {
  allow: "user", always: "user", deny: "deny", abort: "muted",
  rule: "ok", readonly: "muted", auto: "ok", reviewed: "ok", pending: "wait",
};
const FILTERS: Filter[] = ["all", "asked", "denied"];

/** What it asked about; nothing when that is only the tool's name again. */
function askedTarget(interaction: Interaction) {
  const target = permissionTarget(interaction);
  return target === interaction.tool_name ? "" : target;
}

/** The card in the conversation that shows a decision's call, or nothing while there is none. */
function cardOf(
  row: DecisionRow, index: Map<string, SubagentInfo>,
): { callId: string; agentTaskId?: string } | undefined {
  const agent = row.agentTaskId ? index.get(row.agentTaskId)
    : [...index.values()].find((item) => row.callId && item.tool_call_id === row.callId);
  const card = agent && subagentCard(index, agent);
  if (card) return card;
  return row.callId && !row.agentTaskId ? { callId: row.callId } : undefined;
}

/** One decision. It leads to its call in the conversation when that is there to show. */
function LogRow({ row, onOpen }: { row: DecisionRow; onOpen?: () => void }) {
  const tr = useT();
  const content = <>
    <span className="pl-ic"><Icon name={ICONS[row.decision]} size={12} strokeWidth={2.2} /></span>
    <span className="pl-main">
      <span className="pl-top"><span className="pl-tool">{shownTool(row.tool)}</span>
        {row.target && <code className="pl-target" title={row.target}>{row.target}</code>}
      </span>
      <span className="pl-why">
        {tr(`web.permissions.log.${row.decision}`)}
        {row.rule && <> · <code>{row.rule}</code></>}
        {row.reason && <> · {row.reason}</>}
      </span>
    </span>
    {row.timestamp && <span className="pl-time">
      {new Date(row.timestamp * 1000).toLocaleTimeString(getLocale(), { hour: "2-digit", minute: "2-digit" })}
    </span>}
  </>;
  const className = `pl ${row.decision} ${TONES[row.decision]}`;
  return <li>{onOpen
    ? <button type="button" className={className} title={tr("web.subagent.show_in_chat")} onClick={onOpen}>{content}</button>
    : <div className={className}>{content}</div>}</li>;
}

/** The log has one word for every saved answer, however long it lasts. */
const logged = (answer: ApprovalDecision): Decision => answer === "session" ? "always" : answer;

function decision(item: TimelineItem): DecisionRow | undefined {
  if (item.kind === "approval" && item.decision && item.interaction) {
    const { tool_name: tool = "", agent_task_id: agentTaskId } = item.interaction;
    return { id: item.id, tool, target: askedTarget(item.interaction), decision: logged(item.decision), agentTaskId };
  }
  if (item.kind !== "tool" && item.kind !== "shell" && item.kind !== "edit") return;
  const data = item.result?.data;
  const payload = data && typeof data === "object" ? data : item.result;
  const permission = (payload as {
    permission?: { decision?: string; auto?: boolean; rule?: string };
  } | undefined)?.permission;
  const target = ["command", "path", "file", "file_path", "url", "title"].map((key) => item.arguments?.[key]).find((value) => typeof value === "string");
  const row = {
    id: item.id, tool: item.name ?? "", target: typeof target === "string" ? target : "", callId: item.call_id ?? item.id,
  };
  const audit = item.result?.permission_audit as PermissionAudit | undefined;
  if (audit?.decision) {
    const asked = audit.source === "approval";
    let outcome: Decision = "auto";
    if (audit.decision !== "allow") outcome = "deny";
    else if (asked) outcome = audit.remembered ? "always" : logged(item.approval ?? "allow");
    else if (audit.source === "auto_review") outcome = "reviewed";
    else if (audit.source === "rule_config") outcome = "rule";
    else if (audit.read_only) outcome = "readonly";
    return { ...row, decision: outcome, timestamp: audit.decided_at, asked, rule: permission?.rule,
      reason: reviewReason(audit) };
  }
  if (item.approval) return { ...row, decision: logged(item.approval), asked: true };
  if (permission?.decision === "deny") return { ...row, decision: "deny" };
  if (permission?.auto && permission.rule) return { ...row, decision: "rule", rule: permission.rule };
}

export function InspectorPermissionActivity({ state, sessionId, respond, onShow }: {
  state: ViewState;
  sessionId: string;
  respond?: (id: string, answer: unknown) => Promise<boolean>;
  /** Shows a call in the conversation. */
  onShow?: ShowCall;
}) {
  const tr = useT();
  const [filter, setFilter] = useState<Filter>("all");
  const [showReads, setShowReads] = useState(false);
  const pending = state.pending_interactions.filter((item) => item.kind === "permission");
  const agents = useMemo(() => subagentIndex(state.agents, state.subagents), [state.agents, state.subagents]);
  const recorded = (state.timeline ?? []).flatMap((item) => decision(item) ?? []).reverse();
  const waiting: DecisionRow[] = pending.map((item) => ({
    id: item.request_id, tool: item.tool_name ?? "", target: askedTarget(item), decision: "pending",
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
          const card = onShow && cardOf(row, agents);
          return <LogRow key={row.id} row={row} onOpen={card && (() => onShow(card.callId, card.agentTaskId))} />;
        })}
      </ul>}
    </section>
  </div>;
}

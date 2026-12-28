import { formatTokens } from "../../numbers";
import { useT } from "../../i18n";
import { MarkdownContent } from "../code/Markdown";
import { Expandable, RawData } from "./StructuredOutput";
import { failureText } from "./values";

/** Tools that start or look at a subagent; each returns the same view of it. */
export const AGENT_TOOLS = new Set(["spawn_agent", "get_agent", "wait_agent", "cancel_agent", "message_agent", "merge_agent"]);

const STATUSES = new Set(["running", "completed", "failed", "cancelled", "timed_out", "rejected"]);

type AgentRecord = Record<string, unknown> & { agent_task_id: string };

/** The result as a subagent view, when it is one. */
export function agentRecord(value: unknown): AgentRecord | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const record = value as Record<string, unknown>;
  return typeof record.agent_task_id === "string" ? record as AgentRecord : null;
}

const text = (value: unknown) => (typeof value === "string" ? value.trim() : "");
const count = (value: unknown) => (typeof value === "number" ? value : null);

function useFields(record: AgentRecord): Array<[string, string]> {
  const tr = useT();
  const status = text(record.status);
  const used = count(record.steps_used);
  const budget = count(record.step_budget);
  const usage = record.usage && typeof record.usage === "object" ? record.usage as Record<string, unknown> : {};
  const tokens = count(usage.total_tokens);
  const fields: Array<[string, string]> = [];
  if (status) fields.push([tr("web.agent_output.status"),
    STATUSES.has(status) ? tr(`web.subagent.status.${status}`) : status]);
  if (used !== null && budget) fields.push([tr("web.agent_output.steps"), tr("web.subagent.steps", { used, budget })]);
  if (tokens) fields.push([tr("web.agent_output.tokens"), tr("web.subagent.tokens", { count: formatTokens(tokens) })]);
  const depth = count(record.depth);
  if (depth && depth > 1) fields.push([tr("web.agent_output.depth"), String(depth)]);
  const files = (value: unknown) => (Array.isArray(value) ? value : [])
    .map((item) => (typeof item === "string" ? item : text((item as { file?: unknown } | null)?.file))).filter(Boolean);
  const merged = files(record.merged_files);
  const conflicts = files(record.conflicts);
  if (merged.length) fields.push([tr("web.agent_output.merged"), merged.join(", ")]);
  if (conflicts.length) fields.push([tr("web.agent_output.conflicts"), conflicts.join(", ")]);
  fields.push([tr("web.agent_output.id"), record.agent_task_id]);
  return fields;
}

/**
 * A subagent tool's result, laid out the same way every time: the task, its state,
 * and what it answered. Under a spawn_agent call the answer is in the subagent card that follows.
 */
export function AgentOutput({ name, record, display }: {
  name: string; record: AgentRecord;
  /** ToolResult.display, which names a common failure. */
  display?: unknown;
}) {
  const tr = useT();
  const fields = useFields(record);
  const task = text(record.description);
  const answer = text(record.result);
  const error = failureText(display, text(record.error));
  const message = text(record.message);
  return <div className="structured-output agent-output">
    {task && <section className="so-prose">
      <div className="so-label">{tr("web.subagent.task")}</div>
      <Expandable><p className="agent-output-task">{task}</p></Expandable>
    </section>}
    <dl className="so-fields">
      {fields.map(([key, value]) => <div key={key} className="so-field"><dt>{key}</dt><dd>{value}</dd></div>)}
    </dl>
    {message && <p className="agent-output-note">{message}</p>}
    {error && <p className="agent-output-error" role="status">{error}</p>}
    {answer && name !== "spawn_agent" && <section className="so-prose">
      <div className="so-label">{tr("web.subagent.answer")}</div>
      <Expandable><div className="markdown-body"><MarkdownContent content={answer} /></div></Expandable>
    </section>}
    <RawData value={record} />
  </div>;
}

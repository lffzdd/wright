import { useT } from "../../i18n";
import { useSubagents } from "./subagentIndex";

/** Who is asking on an approval card when it is not the main agent. */
export function SubagentBadge({ taskId }: { taskId: string }) {
  const tr = useT();
  const agent = useSubagents().get(taskId);
  const label = agent?.task ? tr("web.approval.from_subagent", { task: agent.task })
    : tr("web.subagent", { id: taskId });
  return <p className="approval-origin" title={agent?.task}>{label}</p>;
}

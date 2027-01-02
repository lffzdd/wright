import { useT } from "../../i18n";
import type { TimelineItem } from "../../types";
import { toolCardFromState, toolCardFromTimeline } from "../cards/ToolCard";
import { MarkdownContent } from "../code/Markdown";
import { SubagentGlyph } from "./SubagentGlyph";
import { subagentTitle, useSubagents, useSubagentScope, type SubagentInfo } from "./subagentIndex";
import { listSubagentSteps, type SubagentStep } from "./subagentSteps";
import { subagentTone } from "./subagentText";

type OpenSubagent = (taskId: string) => void;

/** A step in full. A subagent this one started is a link to its own details. */
function StepView({ step, running, onOpen }: { step: SubagentStep; running: boolean; onOpen?: OpenSubagent }) {
  const index = useSubagents();
  const sessionId = useSubagentScope()?.sessionId;
  if (step.kind === "text") {
    return <div className="subagent-step-text markdown-body"><MarkdownContent content={step.text} /></div>;
  }
  if (step.kind === "told") return null;
  const child = step.name === "spawn_agent"
    ? [...index.values()].find((agent) => agent.tool_call_id === step.id) : undefined;
  if (child) {
    return <button type="button" className="subagent-child" disabled={!onOpen} onClick={() => onOpen?.(child.task_id)}>
      <SubagentGlyph tone={subagentTone(child)} /><span>{subagentTitle(child)}</span>
    </button>;
  }
  if (step.item) return toolCardFromTimeline(step.item, sessionId, false, running && step.phase === "running");
  return toolCardFromState(step.tool!, sessionId, undefined, running);
}

export function SubagentSteps({ steps, running, onOpen }: {
  steps: SubagentStep[]; running: boolean; onOpen?: OpenSubagent;
}) {
  return <div className="subagent-steps">
    {steps.map((step) => <StepView key={step.id} step={step} running={running} onOpen={onOpen} />)}
  </div>;
}

/** What a subagent did since it was last told something, without its answer. `items` is the kept record. */
export function SubagentStepList({ agent, items, failed, onOpen }: {
  agent: SubagentInfo; items: TimelineItem[] | null; failed: boolean; onOpen?: OpenSubagent;
}) {
  const tr = useT();
  const running = agent.status === "running";
  const steps = listSubagentSteps(agent, items);
  return <>
    {failed && !items && <p className="hint" role="status">{tr("web.subagent.load_failed")}</p>}
    {!steps.length && running && <p className="hint" role="status">{tr("web.working")}</p>}
    {steps.length > 0 && <SubagentSteps steps={steps} running={running} onOpen={onOpen} />}
  </>;
}

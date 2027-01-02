import { useT } from "../../i18n";
import type { TimelineItem } from "../../types";
import { toolCardFromState, toolCardFromTimeline } from "../cards/ToolCard";
import { MarkdownContent } from "../code/Markdown";
import { SubagentGlyph } from "./SubagentGlyph";
import { subagentTitle, useSubagents, useSubagentScope, type SubagentInfo } from "./subagentIndex";
import { listSubagentSteps, type SubagentStep } from "./subagentSteps";
import { subagentTone } from "./subagentText";

type OpenSubagent = (taskId: string) => void;

/** Something it was told after it had started. */
function Told({ text }: { text: string }) {
  const tr = useT();
  return <div className="subagent-told"><span>{tr("web.subagent.told")}</span><p>{text}</p></div>;
}

/** A step in full. A subagent this one started is a link to its own details. */
function StepView({ step, running, onOpen }: { step: SubagentStep; running: boolean; onOpen?: OpenSubagent }) {
  const index = useSubagents();
  const sessionId = useSubagentScope()?.sessionId;
  if (step.kind === "text") {
    return <div className="subagent-step-text markdown-body"><MarkdownContent content={step.text} /></div>;
  }
  if (step.kind === "told") {
    return <Told text={step.text} />;
  }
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

/** Every step a subagent took, in order, without its final answer. `items` is the kept record, once loaded. */
export function SubagentStepList({ agent, items, failed, onOpen, told = [], latest = false }: {
  agent: SubagentInfo; items: TimelineItem[] | null; failed: boolean; onOpen?: OpenSubagent;
  /** What it was just told and has not read yet. */
  told?: string[];
  /** Only what it did since it was last told something. */
  latest?: boolean;
}) {
  const tr = useT();
  const running = agent.status === "running";
  const all = listSubagentSteps(agent, items);
  const since = latest ? all.map((step) => step.kind).lastIndexOf("told") + 1 : 0;
  const steps = all.slice(since);
  const missing = failed && !items;
  return <>
    {missing && <p className="hint" role="status">{tr("web.subagent.load_failed")}</p>}
    {!steps.length && running && <p className="hint" role="status">{tr("web.working")}</p>}
    {!all.length && !running && items && <p className="hint">{tr("web.subagent.no_steps")}</p>}
    {steps.length + told.length > 0 && <div className="subagent-steps">
      {steps.map((step) => <StepView key={step.id} step={step} running={running} onOpen={onOpen} />)}
      {told.map((text, index) => <Told key={`${index}:${text}`} text={text} />)}
    </div>}
  </>;
}

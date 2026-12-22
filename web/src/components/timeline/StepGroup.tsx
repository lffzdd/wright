import { ReasoningRow } from "../cards/Messages";
import { toolCardFromState, toolCardFromTimeline } from "../cards/ToolCard";
import type { Step } from "./steps";
import { SubagentGroup } from "./SubagentGroup";

export type { RevealCall } from "./revealCall";
export { RevealCallContext } from "./revealCall";

function StepRow({ step, sessionId, enter, live, thinking }: {
  step: Step; sessionId?: string; enter?: boolean; live?: boolean; thinking?: boolean;
}) {
  // Settled reasoning is `<record>:reason` in the timeline and `<record>:reasoning` in the context.
  const reasoningId = step.item?.id.endsWith(":reason") ? `${step.item.id}ing` : undefined;
  if (step.kind === "reasoning") {
    return <ReasoningRow text={step.item?.text || ""} durationMs={step.durationMs} enter={enter} live={thinking} contextId={reasoningId} />;
  }
  return step.item ? toolCardFromTimeline(step.item, sessionId, enter, live)
    : toolCardFromState(step.tool!, sessionId, enter, live);
}

/** Runs of steps that show as one block: consecutive delegations together, anything else alone. */
function blocks(steps: Step[]): Step[][] {
  const result: Step[][] = [];
  for (const step of steps) {
    const last = result.at(-1);
    if (step.name === "spawn_agent" && last?.[0].name === "spawn_agent") last.push(step);
    else result.push([step]);
  }
  return result;
}

/**
 * Consecutive tools and reasoning in a turn, shown flat like the reference
 * transcript, with no summary fold.
 */
export function StepGroup({ steps, live, thinkingId, sessionId, entering }: {
  steps: Step[];
  live: boolean;
  /** The reasoning the model is writing now: it streams open, the rest stay folded. */
  thinkingId?: string;
  sessionId?: string;
  entering: (key: string) => boolean;
}) {
  // No wrapper element: timeline subgrid expects `.tl-indent` as direct rows (`grid-column: 2`).
  return <>
    {blocks(steps).map((block) => {
      const [step] = block;
      const shared = { sessionId, enter: entering(step.key), live };
      if (step.name === "spawn_agent") return <SubagentGroup key={step.key} steps={block} {...shared} />;
      return <StepRow key={step.key} step={step} {...shared}
        thinking={live && step.kind === "reasoning" && step.item?.id === thinkingId} />;
    })}
  </>;
}

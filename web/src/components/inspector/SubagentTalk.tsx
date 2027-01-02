import { CaretRight } from "@phosphor-icons/react";
import { useContext, useEffect, useRef, useState } from "react";
import { useT } from "../../i18n";
import type { TimelineItem } from "../../types";
import { FoldedCardsContext } from "../cards/foldedCards";
import { MarkdownContent } from "../code/Markdown";
import { goesOn, SubagentContext, subagentTitle, type SubagentInfo } from "../timeline/subagentIndex";
import { SubagentSteps } from "../timeline/SubagentStepList";
import { subagentRounds, type SubagentRound, type SubagentStep } from "../timeline/subagentSteps";
import { usePinnedScroll } from "../timeline/usePinnedScroll";

/** More of what was asked than this is folded. */
const ASKED_CHARS = 280;
const ASKED_LINES = 6;

/** What each call to this subagent asked, in order. */
function useAsked(agent: SubagentInfo): string[] {
  const { calls } = useContext(SubagentContext);
  return [...(calls ?? [])]
    .filter(([id, call]) => id === agent.tool_call_id || goesOn(call.arguments) === agent.task_id)
    .map(([, call]) => String(call.arguments?.task ?? "").trim()).filter(Boolean);
}

/** What the main agent or the person told it, as a message of theirs. */
function Asked({ who, text }: { who: string; text: string }) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const long = text.length > ASKED_CHARS || text.split("\n").length > ASKED_LINES;
  return <div className="subagent-asked">
    <span>{who}</span>
    <div><p data-clipped={(long && !open) || undefined}>{text}</p>
      {long && <button type="button" className="msg-fold" aria-expanded={open} onClick={() => setOpen(!open)}>
        {tr(open ? "web.message_less" : "web.message_more")}</button>}</div>
  </div>;
}

/** Its steps in a box that scrolls: open while it works, folded behind what it said in the end. */
function Process({ steps, running, answered, onOpen }: {
  steps: SubagentStep[]; running: boolean; answered: boolean; onOpen: (taskId: string) => void;
}) {
  const tr = useT();
  const [toggled, setToggled] = useState<boolean | null>(null);
  const open = toggled ?? (running || !answered);
  const scroll = usePinnedScroll(running, answered ? "top" : "mark");
  return <section className="subagent-block">
    <button type="button" aria-expanded={open} onClick={() => setToggled(!open)}>
      <span className="subagent-section-label"><CaretRight size={12} className="tool-chev" aria-hidden="true" />
        {`${tr("web.subagent.steps_heading")} · ${steps.length}`}</span>
    </button>
    {open && <div className="subagent-block-scroll" tabIndex={0} role="region"
      aria-label={tr("web.subagent.steps_heading")} {...scroll}>
      <div><FoldedCardsContext.Provider value={true}>
        <SubagentSteps steps={steps} running={running} onOpen={onOpen} />
      </FoldedCardsContext.Provider></div>
    </div>}
  </section>;
}

/** Everything that was said to a subagent, what it did about it, and its answers. Opens at the latest exchange. */
export function SubagentTalk({ agent, parent, items, failed, sent, onOpen }: {
  agent: SubagentInfo; parent?: SubagentInfo; items: TimelineItem[] | null; failed: boolean;
  /** Just told by the person, and not in its record yet. */
  sent: string[];
  onOpen: (taskId: string) => void;
}) {
  const tr = useT();
  const calls = useAsked(agent);
  const latest = useRef<HTMLDivElement>(null);
  const running = agent.status === "running";
  const loading = !items && !failed && agent.rounds > 1;
  const kept = subagentRounds(agent, items);
  // Without its record only the latest answer is known, and that belongs to the latest call.
  if (!items && calls.length > 1) kept[0].asked = calls.at(-1)!;
  const rounds: SubagentRound[] = [...kept, ...sent.map((asked) => ({ asked, steps: [], answer: "" }))];
  const count = loading ? 0 : rounds.length;
  useEffect(() => { if (count > 1) latest.current?.scrollIntoView?.({ block: "start" }); }, [count]);
  const whoAsked = (asked: string, index: number) => {
    if (parent) return subagentTitle(parent);
    const byAgent = index === 0 || (index < kept.length && calls.some((task) => asked.includes(task)));
    return tr(byAgent ? "web.subagent.main_agent" : "web.you");
  };
  if (loading) return <p className="hint" role="status">{tr("web.panel.loading")}</p>;
  return <div className="subagent-talk">
    {failed && !items && <p className="hint" role="status">{tr("web.subagent.load_failed")}</p>}
    {rounds.map(({ asked, steps, answer }, index) => {
      const last = index === rounds.length - 1;
      const working = running && last;
      return <div className="subagent-round" key={index} ref={last ? latest : undefined}>
        {asked && <Asked who={whoAsked(asked, index)} text={asked} />}
        {steps.length > 0 && <Process steps={steps} running={working} answered={Boolean(answer)} onOpen={onOpen} />}
        {answer && <div className="subagent-answer markdown-body"><MarkdownContent content={answer} /></div>}
        {working && !steps.length && !answer && <p className="hint" role="status">{tr("web.working")}</p>}
      </div>;
    })}
  </div>;
}

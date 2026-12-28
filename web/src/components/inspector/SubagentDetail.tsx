import { CaretLeft, CaretRight } from "@phosphor-icons/react";
import { useState, type ReactNode } from "react";
import { useT } from "../../i18n";
import type { TimelineItem, ViewState } from "../../types";
import { FoldedCardsContext } from "../cards/foldedCards";
import { MarkdownContent } from "../code/Markdown";
import { FileContext } from "../code/openFile";
import { useSessionFiles } from "../code/useFileResolver";
import { StopSubagents } from "../timeline/StopSubagent";
import { SubagentCallData } from "../timeline/SubagentCall";
import { SubagentGlyph } from "../timeline/SubagentGlyph";
import {
  subagentCard, SubagentContext, subagentTitle, useSubagentView, type SubagentInfo,
} from "../timeline/subagentIndex";
import { SubagentStepList } from "../timeline/SubagentStepList";
import {
  stopReason, subagentAnswer, subagentStatus, subagentSummary, subagentTone, subagentUsage,
} from "../timeline/subagentText";
import { usePinnedScroll } from "../timeline/usePinnedScroll";
import { useSubagentTimeline } from "../timeline/useSubagentTimeline";
import { useNow } from "../ui/useNow";
import { RequestHistoryDialog } from "./RequestHistoryDialog";
import { SubagentChanges, SubagentMessage } from "./SubagentActions";

type StepsProps = {
  agent: SubagentInfo; items: TimelineItem[] | null; failed: boolean; onOpen: (taskId: string) => void;
  /** Just told, and not in its record yet. */
  told: string[];
};

/** What supports the answer, in a grey block that opens on a click. `preview` shows while it is folded. */
function Block({ label, preview, open, onToggle, children }: {
  label: string; preview?: string; open: boolean; onToggle: () => void; children: ReactNode;
}) {
  return <section className="subagent-block">
    <button type="button" aria-expanded={open} onClick={onToggle}>
      <span className="subagent-section-label">
        <CaretRight size={12} className="tool-chev" aria-hidden="true" />{label}
      </span>
      {!open && preview && <span className="subagent-task-clip">{preview}</span>}
    </button>
    {open && children}
  </section>;
}

/** What it was told: two lines, and all of it on a click. */
function TaskBlock({ task }: { task: string }) {
  const label = useT()("web.subagent.task");
  const [open, setOpen] = useState(false);
  return <Block label={label} preview={task} open={open} onToggle={() => setOpen(!open)}>
    <div className="subagent-block-scroll" tabIndex={0} role="region" aria-label={label}>
      <p className="subagent-task-text">{task}</p>
    </div>
  </Block>;
}

/** The steps in a box that scrolls, and follows the latest one while the subagent runs. */
function StepsBox(props: StepsProps) {
  const tr = useT();
  const { agent } = props;
  const scroll = usePinnedScroll(agent.status === "running", subagentAnswer(agent) ? "top" : "mark");
  return <div className="subagent-block-scroll" tabIndex={0} role="region"
    aria-label={tr("web.subagent.steps_heading")} {...scroll}>
    <div>
      <FoldedCardsContext.Provider value={true}><SubagentStepList {...props} /></FoldedCardsContext.Provider>
    </div>
  </div>;
}

/** Folded once there is an answer to read; before that the steps are all there is. The person's choice stays. */
function StepsBlock(props: StepsProps) {
  const tr = useT();
  const { agent } = props;
  const [toggled, setToggled] = useState<boolean | null>(null);
  const open = toggled ?? !subagentAnswer(agent);
  return <Block label={[tr("web.subagent.steps_heading"), agent.steps].filter(Boolean).join(" · ")}
    open={open} onToggle={() => setToggled(!open)}>
    <StepsBox {...props} />
  </Block>;
}

/** What most people never need: usage, model requests, and the call as it was made. */
function MoreBlock({ agent, sessionId, requestIds }: {
  agent: SubagentInfo; sessionId: string; requestIds: string[];
}) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const [showsRequests, setShowsRequests] = useState(false);
  const usage = subagentUsage(agent, tr);
  return <Block label={tr("web.subagent.more")} open={open} onToggle={() => setOpen(!open)}>
    <div className="subagent-more">
      <dl className="so-fields">
        {usage && <div className="so-field"><dt>{tr("web.agent_output.tokens")}</dt><dd>{usage}</dd></div>}
        <div className="so-field"><dt>{tr("web.agent_output.id")}</dt><dd>{agent.task_id}</dd></div>
      </dl>
      {requestIds.length > 0 && <button type="button" className="text-button subagent-requests"
        onClick={() => setShowsRequests(true)}>{tr("web.subagent.requests", { count: requestIds.length })}</button>}
      <SubagentCallData agent={agent} />
    </div>
    {showsRequests && <RequestHistoryDialog sessionId={sessionId} requestIds={requestIds}
      onClose={() => setShowsRequests(false)} />}
  </Block>;
}

/** Everything about one subagent in the order it happened: its task, its steps, its answer; the rest is folded. */
export function SubagentDetail({ state, agent, index, onOpen, back, onShow, onAsk }: {
  state: ViewState;
  agent: SubagentInfo;
  index: Map<string, SubagentInfo>;
  /** Opens another subagent's details, or the overview for null. */
  onOpen: (taskId: string | null) => void;
  /** Contextual return target when opened from another inspector tab. */
  back?: { label: string; onClick: () => void };
  /** Scrolls the conversation to a subagent's row. */
  onShow?: (callId: string, agentTaskId: string) => void;
  /** Puts a request into the composer. */
  onAsk?: (text: string) => void;
}) {
  const tr = useT();
  const [sent, setSent] = useState<string[]>([]);
  // It reads what it is told between two steps, so its record has it once it went on.
  const { data, failed } = useSubagentTimeline(agent, true, sent.length ? agent.steps ?? 0 : 0);
  const { session_id: sessionId, active } = state.session;
  const recorded = (data?.items ?? []).filter((item) => item.kind === "text" && item.role === "user");
  const told = sent.filter((text) => !recorded.some((item) => item.text?.includes(text)));
  const parent = index.get(agent.parent_id);
  const card = subagentCard(index, agent);
  const answer = subagentAnswer(agent);
  const now = useNow(agent.status === "running");
  const reason = stopReason(agent, tr);
  const backLabel = parent ? subagentTitle(parent) : (back?.label || tr("web.tab.task"));
  const handleBack = () => {
    if (parent) { onOpen(parent.task_id); return; }
    if (back) { back.onClick(); return; }
    onOpen(null);
  };
  return <div className="inspector-body in-body subagent-detail" role="region" id="inspector-panel-task"
    aria-label={subagentTitle(agent)}>
    <header className="subagent-detail-head">
      <div className="subagent-detail-nav">
        <button type="button" className="text-button" onClick={handleBack}>
          <CaretLeft size={12} aria-hidden="true" />{backLabel}
        </button>
        {onShow && card && <button type="button" className="text-button"
          onClick={() => onShow(card.callId, card.agentTaskId)}>{tr("web.subagent.show_in_chat")}</button>}
      </div>
      <h3>{subagentTitle(agent)}</h3>
      <div className="subagent-detail-state" data-status={subagentTone(agent)}>
        <SubagentGlyph tone={subagentTone(agent)} />
        <span className="subagent-status">{tr(`web.subagent.status.${subagentStatus(agent)}`)}</span>
        <span className="subagent-meta">{subagentSummary(agent, tr, now)}</span>
        <StopSubagents agents={[agent]} />
      </div>
      {reason && <p className="subagent-reason">{reason}</p>}
    </header>
    {agent.task && <TaskBlock task={agent.task} />}
    <StepsBlock agent={agent} items={data?.items ?? null} failed={failed} onOpen={onOpen} told={told} />
    {answer && <section className="subagent-answer-section">
      <h4>{tr("web.subagent.answer")}</h4>
      <div className="subagent-answer markdown-body"><MarkdownContent content={answer} /></div>
    </section>}
    <SubagentChanges agent={agent} sessionId={sessionId} onAsk={onAsk}
      canMerge={Boolean(active) && agent.status !== "running"} />
    <MoreBlock agent={agent} sessionId={sessionId} requestIds={active ? data?.requests ?? [] : []} />
    {active && !agent.parent_id && <SubagentMessage agent={agent} sessionId={sessionId}
      onSent={(text) => setSent((before) => [...before, text])} />}
  </div>;
}

/** The details of `taskId`, or `children` (the overview) when none is open or it is gone. */
export function SubagentPanel({ state, taskId, onOpen, back, onShow, onAsk, children }: {
  state: ViewState; taskId: string | null; children: ReactNode;
  onOpen: (taskId: string | null) => void; back?: { label: string; onClick: () => void };
  onShow?: (callId: string, agentTaskId: string) => void;
  onAsk?: (text: string) => void;
}) {
  const view = useSubagentView(state);
  const files = useSessionFiles(state);
  const agent = view.index.get(taskId ?? "");
  if (!agent) return <>{children}</>;
  return <FileContext.Provider value={files}><SubagentContext.Provider value={view}>
    <SubagentDetail key={agent.task_id} state={state} agent={agent} index={view.index}
      onOpen={onOpen} back={back} onShow={onShow} onAsk={onAsk} />
  </SubagentContext.Provider></FileContext.Provider>;
}

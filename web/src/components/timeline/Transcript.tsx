import { Info } from "@phosphor-icons/react";
import { Fragment, memo, useMemo, type ReactNode } from "react";
import type { TimelineItem, ViewState } from "../../types";
import { AssistantMessage, UserMessage } from "../cards/Messages";
import { splitSentText } from "../session/sentText";
import { CARD_NOTICES, CommandNotice } from "./CommandNotice";
import { CompactionDivider } from "./CompactionDivider";
import { HistoryTurns } from "./HistoryTurns";
import { LatestPlanContext } from "./latestPlan";
import { present } from "../../i18n";
import { QueueReason, type QueueHolder } from "./QueueReason";
import { StepGroup } from "./StepGroup";
import { OwnCommand } from "./OwnCommand";
import { spawnCallIds, UnplacedSubagents } from "./SubagentGroup";
import { persisted, segmentId, TurnBlock, type MessageActions } from "./TurnBlock";
import { TurnProcess } from "./TurnProcess";
import {
  appendStep, latestPlanCall, narrationIds, segmentTimeline, stepFromTool, streamingReasoningId, suggestionsLast,
  type Segment,
} from "./steps";
import { startsTurn, summarizeTurns, turnKeys } from "./turnSummary";
import { BlocksDivider } from "./BlocksDivider";
import { SentBlocks } from "./SentBlocks";
import { blockHistory, decidedBlocks } from "./offer";
import { ImportedDivider, MovedDivider } from "./MovedDivider";
import { WakeDivider } from "./WakeDivider";

const NO_ITEMS: TimelineItem[] = [];

/** What Wright is doing about a problem: said while it does it, and over with the next notice or a failed turn. */
const PASSING = new Set(["notice.model_retry", "notice.context_overflow", "notice.compacting"]);

function stillPassing(state: ViewState): boolean {
  if (state.active_turn || state.session.execution === "running") return true;
  return state.timeline?.at(-1)?.kind !== "status";
}

/** Of these only the last one says something. */
const REPLACED = new Set(["notice.context_compact", ...CARD_NOTICES]);

/** Leaves out what a later notice of the same kind replaced, and keeps the last five. */
const visibleNotices = (notices: ViewState["notices"], passing: boolean) => notices
  .filter((notice, index, all) => !PASSING.has(notice.code ?? "") || (passing && index === all.length - 1))
  .filter((notice, index, all) => !REPLACED.has(notice.code ?? "")
    || !all.slice(index + 1).some((item) => item.code === notice.code))
  .slice(-5);

/** Notices that say the same one after another, as one line with how often it was said. */
function NoticeList({ state }: { state: ViewState }) {
  const lines: { id: string; text: string; count: number; card?: ViewState["notices"][number] }[] = [];
  for (const notice of visibleNotices(state.notices, stillPassing(state))) {
    const text = present(notice.code, notice.params, notice.text);
    const last = lines.at(-1);
    if (CARD_NOTICES.has(notice.code ?? "")) lines.push({ id: notice.id, text, count: 1, card: notice });
    else if (last?.text === text) last.count += 1;
    else lines.push({ id: notice.id, text, count: 1 });
  }
  return lines.map((line) => line.card
    ? <CommandNotice key={line.id} code={line.card.code ?? ""} params={line.card.params ?? {}} session={state.session} />
    : <div className="system-notice" role="status" key={line.id}>
    <Info size={13} aria-hidden="true" /><span>{line.text}</span>
    {line.count > 1 && <span className="notice-count">×{line.count}</span>}
  </div>);
}

const isUserText = (item: { kind: string; role?: string }) => item.kind === "text" && item.role === "user";

type ItemSegment = Extract<Segment, { type: "item" }>;

/** A message, what woke the agent, the person's own command or a compaction marker stands between turns, not in one. */
const standsAlone = (segment: Segment): segment is ItemSegment => (
  segment.type === "item" && (isUserText(segment.item) || ["compaction", "command", "wake", "moved", "imported"].includes(segment.item.kind))
);

/** What the transcript needs to know about each settled or running turn, read off the timeline once. */
function indexTurns(timeline: TimelineItem[]) {
  const keys = turnKeys(timeline);
  const keyOf = new Map<string, string>();
  const ordinals = new Map<string, number>();
  const replies = new Map<string, TimelineItem>();
  let messages = 0;
  timeline.forEach((item, index) => {
    const key = keys[index];
    keyOf.set(item.id, key);
    if (startsTurn(item) && !ordinals.has(key)) {
      if (item.kind !== "wake" && item.kind !== "moved" && item.kind !== "imported") messages += 1;
      // The requests of a turn that an event started are listed with the message before it.
      if (messages) ordinals.set(key, messages - 1);
    }
    if (key && item.kind === "text" && item.role === "assistant" && item.text) replies.set(key, item);
  });
  return { keys, keyOf, ordinals, replies, summaries: summarizeTurns(timeline, keys) };
}

export type TranscriptProps = {
  state: ViewState;
  userLabel?: string;
  timestamp?: string;
  entering: (key: string) => boolean;
  /** The session that this one waits for. */
  queuedBehind?: QueueHolder;
  /** Same object while the actions on offer are the same, so finished turns need not render again. */
  messageActions?: MessageActions;
  onViewChanges?: () => void;
  onSuggest?: (text: string) => void;
  /** Opens the model requests of the user turn at this position, counted from 0. */
  onViewRequests: (ordinal: number) => void;
};

/**
 * The conversation itself. It renders when the session's view changes and not when only the page
 * around it does, such as the composer on every keystroke.
 */
export const Transcript = memo(function Transcript({
  state, userLabel, timestamp, entering, messageActions, onViewChanges, onSuggest, onViewRequests, queuedBehind,
}: TranscriptProps) {
  const timeline = state.timeline ?? NO_ITEMS;
  const { keys, keyOf, ordinals, replies, summaries } = useMemo(() => indexTurns(timeline), [timeline]);
  const { changes, taken } = useMemo(() => blockHistory(timeline), [timeline]);
  const activeTurn = state.active_turn?.turn_id;
  const known = new Set(timeline.map((item) => item.id));
  const liveTools = (state.active_turn?.tools ?? []).filter((tool) => !known.has(tool.call_id));
  // The snapshot can be taken after the turn started but before the server
  // recorded the user message; show the prompt until the record arrives.
  const lastUser = [...timeline].reverse().find((item) => isUserText(item) && !item.interjection);
  const inActiveTurn = (item: { turn_id?: string }) => item.turn_id !== undefined && item.turn_id === activeTurn;
  const promptRecorded = timeline.some((item) => item.role === "user" && inActiveTurn(item));
  const activePrompt = state.active_turn?.prompt;
  const pendingPrompt = activePrompt && lastUser?.text !== activePrompt && !promptRecorded ? activePrompt : "";
  const replyTextRecorded = timeline.some((item) => item.kind === "text" && item.role === "assistant" && inActiveTurn(item));
  const liveText = state.active_turn?.content && !replyTextRecorded ? state.active_turn.content : "";
  // Consecutive reasoning and tool calls fold into one group; live tools join
  // the run they continue.
  const segments = segmentTimeline(timeline);
  const liveSteps = liveTools.filter((tool) => tool.name !== "suggest_blocks" || decidedBlocks(tool.data)).map((tool) => stepFromTool(tool, activeTurn));
  // Before the prompt is recorded, live steps render after it instead.
  const liveSegments: Segment[] = [];
  for (const step of liveSteps) appendStep(pendingPrompt ? liveSegments : segments, step);
  const latestPlan = latestPlanCall([...segments, ...liveSegments].flatMap((segment) => (
    segment.type === "steps" ? segment.steps : []
  )));
  // Groups after the latest prompt belong to the running turn.
  let lastPrompt = -1;
  // A message sent mid-turn does not start a turn: steps after it stay live.
  segments.forEach((segment, index) => {
    if (segment.type === "item" && startsTurn(segment.item)) lastPrompt = index;
  });
  const turnRunning = Boolean(state.active_turn);
  // History can only be rewritten when nothing is running, queued or waiting.
  const settled = !turnRunning && !state.queued_commands?.length && !state.pending_interactions.length;
  const actions = settled ? messageActions : undefined;
  const lastUserIndex = lastUser ? timeline.indexOf(lastUser) : -1;
  const editableId = actions && lastUser && persisted(lastUser.id) ? lastUser.id : undefined;
  const lastReply = [...timeline].reverse().find((item) => item.kind === "text" && item.role === "assistant");
  const replyAfterPrompt = lastReply && timeline.indexOf(lastReply) > lastUserIndex;
  const regenerateReplyId = editableId && replyAfterPrompt ? lastReply.id : undefined;
  const narration = narrationIds(timeline, keys, { key: activeTurn, steps: liveSteps.length > 0 });
  // While a turn runs, the newest turn is still open and gets no footer yet.
  const openKey = state.active_turn ? keys[keys.length - 1] : undefined;
  // The summary goes after the turn's last segment, whatever kind it is.
  const segmentKey = (segment: Segment) => {
    const id = segment.type === "steps" ? segment.steps.find((step) => step.item)?.item?.id : segment.item.id;
    return id ? keyOf.get(id) : undefined;
  };
  const closingSegment = new Map<string, number>();
  segments.forEach((segment, index) => {
    const key = segmentKey(segment);
    if (segment.type === "item" && segment.item.role === "user") return;
    if (key && key !== openKey && key !== activeTurn) closingSegment.set(key, index);
  });
  // The newest settled turn keeps its actions in view.
  const latestKey = keys.length && keys[keys.length - 1] !== openKey ? keys[keys.length - 1] : undefined;
  const thinkingId = streamingReasoningId(state.active_turn);
  const sessionId = state.session?.session_id;
  const renderUser = (item: TimelineItem) => {
    const enterKey = item.turn_id !== undefined && !item.interjection ? `user:${item.turn_id}` : item.id;
    const onEdit = actions && item.id === editableId ? () => actions.edit(item.id, splitSentText(item.text || "").typed) : undefined;
    return <UserMessage key={item.id} text={item.text || ""} userLabel={userLabel} timestamp={timestamp} tocId={item.id}
      interjection={item.interjection} enter={entering(enterKey)} onEdit={onEdit}
      images={item.attachments} quotes={item.quotes} sessionId={sessionId} />;
  };
  /** What changed before the message, and the message, or the blocks that it took from a suggestion. */
  const renderSent = (item: TimelineItem) => {
    const change = changes.get(item.id);
    const blocks = taken.get(item.id);
    return <Fragment key={item.id}>
      {change && <BlocksDivider change={change} />}
      {blocks ? <SentBlocks ids={blocks} tocId={item.id} enter={entering(`user:${item.turn_id}`)} /> : renderUser(item)}
    </Fragment>;
  };
  const renderAlone = ({ item }: ItemSegment) => {
    if (item.kind === "command") return <OwnCommand key={item.id} item={item} />;
    if (item.kind === "wake") return <WakeDivider key={item.id} name={item.name} text={item.text} />;
    if (item.kind === "imported") return <ImportedDivider key={item.id} tool={item.tool ?? ""} />;
    if (item.kind === "moved") return <MovedDivider key={item.id} environment={item.environment} branch={item.branch} />;
    if (isUserText(item)) return renderSent(item);
    return <CompactionDivider key={item.id} text={item.text || ""} />;
  };
  const renderTurn = (key: string, nodeKey: string, first: number, cut: Segment[]) => {
    const running = key === openKey || key === activeTurn;
    const group = suggestionsLast(cut, running);
    if (!group.length) return null;
    const reply = replies.get(key);
    const live = turnRunning && !pendingPrompt && first > lastPrompt;
    return <TurnBlock key={nodeKey} turnKey={key} segments={group}
      narrated={group.map((segment) => segment.type === "item" && narration.has(segment.item.id))}
      running={running} closed={closingSegment.has(key)} live={live} latest={key === latestKey}
      footer={closingSegment.get(key) === first + cut.length - 1}
      summary={summaries.get(key)} reply={reply}
      regenerateFrom={reply && reply.id === regenerateReplyId ? editableId : undefined}
      retryFrom={key === latestKey ? editableId : undefined}
      ordinal={ordinals.get(key)} thinkingId={live ? thinkingId : undefined} sessionId={sessionId}
      actions={actions} entering={entering} onViewChanges={onViewChanges} onSuggest={onSuggest}
      onViewRequests={onViewRequests} />;
  };
  const renderTurnGroups = () => {
    const nodes: ReactNode[] = [];
    const shown = new Set<string>();
    let index = 0;
    while (index < segments.length) {
      const first = index;
      const segment = segments[first];
      if (standsAlone(segment)) {
        nodes.push(renderAlone(segment));
        index += 1;
        continue;
      }
      const key = segmentKey(segment) || `turn:${first}`;
      while (index < segments.length && !standsAlone(segments[index])
        && (segmentKey(segments[index]) || `turn:${index}`) === key) index += 1;
      const group = segments.slice(first, index);
      // A message sent mid-turn splits the turn in two; each part needs a key of its own.
      const nodeKey = shown.has(key) ? `${key}:${segmentId(group[0])}` : key;
      shown.add(key);
      nodes.push(renderTurn(key, nodeKey, first, group));
    }
    return nodes;
  };
  return <LatestPlanContext.Provider value={latestPlan}>
    {timeline.length > 0 ? <>
      {renderTurnGroups()}
      {pendingPrompt && <UserMessage text={pendingPrompt}
        images={state.active_turn?.attachments} quotes={state.active_turn?.quotes}
        sessionId={sessionId} userLabel={userLabel} timestamp={timestamp}
        tocId={activeTurn ? `${activeTurn}:user` : "pending-user"}
        enter={entering(activeTurn ? `user:${activeTurn}` : "pending-user")} />}
      {(liveSegments.length > 0 || liveText) && <div className="turn">
        {liveSegments.length > 0 && <TurnProcess running steps={liveSteps} entries={liveSegments.map((segment) => ({
          key: segmentId(segment), folds: segment.type === "steps" && !segment.standalone,
          node: segment.type === "steps" && <StepGroup steps={segment.steps} live={turnRunning} thinkingId={thinkingId}
            sessionId={sessionId} entering={entering} />,
        }))} />}
        {liveText && <AssistantMessage text={liveText} streaming
          enter={entering(activeTurn ? `reply:${activeTurn}` : "live-reply")} />}
      </div>}
    </> : <HistoryTurns state={state} />}
    {state.session.execution === "queued" && <QueueReason session={state.session} holder={queuedBehind} />}
    <UnplacedSubagents placed={spawnCallIds([...segments, ...liveSegments])} />
    <NoticeList state={state} />
  </LatestPlanContext.Provider>;
});

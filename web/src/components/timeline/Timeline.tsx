import { ArrowDown, X } from "@phosphor-icons/react";
import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { present, useT } from "../../i18n";
import type { ViewState } from "../../types";
import { AssistantMessage, UserMessage } from "../cards/Messages";
import { InteractionCard } from "../cards/InteractionCard";
import { PermissionDoneLine, permissionTarget } from "../cards/PermissionRecord";
import { FileContext } from "../code/openFile";
import { useSessionFiles } from "../code/useFileResolver";
import { RevealCallContext, StepGroup, type RevealCall } from "./StepGroup";
import { spawnCallIds, UnplacedSubagents } from "./SubagentGroup";
import { SubagentContext, useSubagentView } from "./subagentIndex";
import { LatestPlanContext } from "./latestPlan";
import { PROCESS_FOLD_MIN_STEPS, TurnProcess } from "./TurnProcess";
import { appendStep, latestPlanCall, narrationIds, segmentTimeline, stepFromTool, streamingReasoningId, type Segment } from "./steps";
import { HistoryTurns } from "./HistoryTurns";
import { useEntrance, useRevealCall, useStickyScroll } from "./timelineHooks";
import { TurnFooter } from "./TurnFooter";
import { RequestHistoryDialog } from "../inspector/RequestHistoryDialog";
import { summarizeTurns, turnKeys } from "./turnSummary";
import { ConversationOutline } from "./ConversationOutline";
import { CompactionDivider } from "./CompactionDivider";
import { OUTLINE_DOCK_MIN_ITEMS, TimelineTOC, useTimelineTOC } from "./toc";

export function InteractionDock({ sessionId, pending, respond, root }: {
  sessionId: string;
  root?: string;
  pending: ViewState["pending_interactions"];
  respond: (requestId: string, answer: unknown) => boolean | Promise<boolean>;
}) {
  if (!pending.length) return null;
  return <div className="interaction-dock" aria-live="polite">
    {pending.map((item) => <InteractionCard key={item.request_id} sessionId={sessionId} interaction={item}
      respond={respond} root={root} />)}
  </div>;
}

const OUTCOME_LABELS: Record<string, string> = { cancelled: "web.turn_cancelled", interrupted: "web.turn_interrupted" };

function TurnOutcome({ status, detail, enter }: { status?: string; detail?: string; enter?: boolean }) {
  const tr = useT();
  const label = tr(OUTCOME_LABELS[status ?? ""] ?? "web.turn_failed");
  return <div className={`turn-outcome ${status === "cancelled" ? status : "failed"}${enter ? " enter" : ""}`} role="status">
    <strong>{label}</strong>
    {detail && <span className="turn-outcome-detail">{detail}</span>}
  </div>;
}

/** Per-message actions; each takes the id of a persisted message. */
export type MessageActions = {
  regenerate: (userMessageId: string) => void;
  edit: (userMessageId: string, text: string) => void;
  fork: (replyId: string) => void;
};

const persisted = (id: string) => /^msg_\d+$/.test(id);

export function QueuedCommands({ items, onCancel }: {
  items: ViewState["queued_commands"]; onCancel: (commandId: string) => void;
}) {
  const tr = useT();
  if (!items.length) return null;
  return <div className="queue">
    {items.map((item, index) => <div className="queue-item q-item" key={item.command_id}>
      <span className="q-tag">{tr("web.queue_n", { n: index + 1 })}</span>
      <span className="q-text">{item.prompt}</span>
      <button type="button" className="icon-button" onClick={() => onCancel(item.command_id)}
        aria-label={tr("web.remove_queued")}><X size={13} /></button>
    </div>)}
  </div>;
}

/** Keeps a compaction notice only if no later one replaced it, and the last five notices. */
const visibleNotices = (notices: ViewState["notices"]) => notices
  .filter((notice, index, all) => notice.code !== "notice.context_compact"
    || !all.slice(index + 1).some((item) => item.code === notice.code))
  .slice(-5);

const isUserText = (item: { kind: string; role?: string }) => item.kind === "text" && item.role === "user";

export function Timeline({
  state, userLabel, timestamp, children, revealCall, messageActions, onViewChanges, onSuggest, restoreScroll = false,
}: {
  state: ViewState;
  restoreScroll?: boolean;
  /** Opens the Changes view from a turn's summary line. */
  onViewChanges?: () => void;
  /** Puts a suggested follow-up into the composer. */
  onSuggest?: (text: string) => void;
  /** Shown only while the session is idle; omitted for read-only history. */
  messageActions?: MessageActions;
  /** A tool call to scroll to, open and highlight; a new `request` repeats it. */
  revealCall?: RevealCall | null;
  userLabel?: string;
  timestamp?: string;
  /** Foot content. Pass a function to mount the jump control inside `.composer-inner`. */
  children?: ReactNode | ((jump: ReactNode) => ReactNode);
}) {
  const tr = useT();
  const scroller = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  // The outline list floats over the conversation; pinned keeps it open after the pointer leaves.
  const [outlinePinned, setOutlinePinned] = useState(false);
  // Which user turn's model requests are open, counted from 0.
  const [requestsTurn, setRequestsTurn] = useState<number | null>(null);
  const { stuck, onScroll, toBottom } = useStickyScroll(scroller, {
    restore: restoreScroll,
    scrollKey: `wright.scroll.${state.session.session_id}`,
    growth: {
      history: state.history.length,
      content: state.active_turn?.content,
      reasoning: state.active_turn?.reasoning,
      tools: state.active_turn?.tools.length,
      timeline: state.timeline?.length,
    },
  });
  const reveal = revealCall ?? null;
  const revealMissed = useRevealCall(scroller, reveal);
  const timeline = state.timeline ?? [];
  const toc = useTimelineTOC(scroller, {
    sessionId: state.session.session_id,
    historyLength: state.history.length,
    activeContent: state.active_turn?.content,
    activeTurnId: state.active_turn?.turn_id,
    timelineLength: timeline.length,
  });
  const entering = useEntrance(state.session.session_id);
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
  const replyRecorded = timeline.some((item) => item.role === "assistant" && inActiveTurn(item));
  const replyTextRecorded = timeline.some((item) => item.kind === "text" && item.role === "assistant" && inActiveTurn(item));
  const liveText = state.active_turn?.content && !replyTextRecorded ? state.active_turn.content : "";
  // Nothing to show for the running turn yet: say it is working.
  const awaitingReply = Boolean(state.active_turn) && !liveText && !liveTools.length && !replyRecorded;
  // Consecutive reasoning and tool calls fold into one group; live tools join
  // the run they continue.
  const segments = segmentTimeline(timeline);
  const liveSteps = liveTools.map((tool) => stepFromTool(tool, activeTurn));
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
    if (segment.type === "item" && isUserText(segment.item) && !segment.item.interjection) lastPrompt = index;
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
  const outlineCompact = toc.items.length < OUTLINE_DOCK_MIN_ITEMS;
  // Each finished turn closes with a summary under its last reply.
  const keys = turnKeys(timeline);
  const turnSummaries = summarizeTurns(timeline, keys);
  const keyOf = new Map(timeline.map((item, index) => [item.id, keys[index]]));
  const turnOrdinal = new Map<string, number>();
  timeline.forEach((item, index) => {
    const key = keys[index];
    if (isUserText(item) && !item.interjection && !turnOrdinal.has(key)) turnOrdinal.set(key, turnOrdinal.size);
  });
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
  const lastAssistantOf = (key: string) => {
    for (let index = timeline.length - 1; index >= 0; index -= 1) {
      const item = timeline[index];
      if (keys[index] === key && item.kind === "text" && item.role === "assistant" && item.text) return item;
    }
    return undefined;
  };
  // The newest settled turn keeps its actions in view.
  const latestKey = keys.length && keys[keys.length - 1] !== openKey ? keys[keys.length - 1] : undefined;
  const footerAt = (segment: Segment, index: number) => {
    const key = segmentKey(segment);
    const summary = key && closingSegment.get(key) === index ? turnSummaries.get(key) : undefined;
    if (!summary || !key) return null;
    const reply = lastAssistantOf(key);
    const canRegenerate = Boolean(actions && editableId && reply && reply.id === regenerateReplyId);
    return <TurnFooter
      key={`${key}:footer`}
      summary={summary}
      latest={key === latestKey}
      enter={entering(`${key}:footer`)}
      reply={reply?.text}
      onViewChanges={onViewChanges}
      onSuggest={onSuggest}
      onRegenerate={canRegenerate ? () => actions?.regenerate(editableId!) : undefined}
      onFork={reply && actions && persisted(reply.id) ? () => actions.fork(reply.id) : undefined}
      onViewRequests={turnOrdinal.has(key) ? () => setRequestsTurn(turnOrdinal.get(key)!) : undefined}
    />;
  };
  const thinkingId = streamingReasoningId(state.active_turn);
  const sessionId = state.session?.session_id;
  const forkHandler = useMemo(() => {
    const cache = new Map<string, () => void>();
    return (id: string) => {
      if (!actions) return undefined;
      let fn = cache.get(id);
      if (!fn) {
        fn = () => actions.fork(id);
        cache.set(id, fn);
      }
      return fn;
    };
  }, [actions]);
  const renderUser = (item: Extract<Segment, { type: "item" }>["item"]) => {
    const enterKey = item.turn_id !== undefined && !item.interjection ? `user:${item.turn_id}` : item.id;
    const onEdit = actions && item.id === editableId ? () => actions.edit(item.id, item.text || "") : undefined;
    return <UserMessage key={item.id} text={item.text || ""} userLabel={userLabel} timestamp={timestamp} tocId={item.id}
      interjection={item.interjection} enter={entering(enterKey)} onEdit={onEdit} />;
  };
  const renderReply = (item: Extract<Segment, { type: "item" }>["item"]) => {
    // A settled turn's last reply hands its actions to the footer row.
    const footerKey = keyOf.get(item.id);
    const hasFooter = Boolean(footerKey && closingSegment.has(footerKey) && turnSummaries.has(footerKey));
    const inFooter = hasFooter && lastAssistantOf(footerKey!)?.id === item.id;
    const canRegenerate = actions && editableId && item.id === regenerateReplyId && !hasFooter;
    return <AssistantMessage key={item.id} contextId={`${item.id}:text`} text={item.text || ""}
      enter={entering(item.turn_id !== undefined ? `reply:${item.turn_id}` : item.id)} actionsInFooter={inFooter}
      narration={narration.has(item.id)}
      onRegenerate={canRegenerate ? () => actions.regenerate(editableId) : undefined}
      onFork={persisted(item.id) ? forkHandler(item.id) : undefined} />;
  };
  const renderSegment = (segment: Segment, index: number) => {
    if (segment.type === "steps") {
      const live = turnRunning && !pendingPrompt && index > lastPrompt;
      return <StepGroup key={segment.key} steps={segment.steps} live={live}
        thinkingId={thinkingId} sessionId={sessionId} entering={entering} />;
    }
    const item = segment.item;
    if (isUserText(item)) return renderUser(item);
    if (item.kind === "text") return renderReply(item);
    if (item.kind === "status") {
      if (!item.text && turnSummaries.get(segmentKey(segment) ?? "")?.ended === item.status) return null;
      return <TurnOutcome key={item.id} status={item.status} enter={entering(item.id)}
        detail={present(item.code, item.params, item.text ?? "")} />;
    }
    if (item.kind === "compaction") return <CompactionDivider key={item.id} text={item.text || ""} />;
    if (item.kind === "approval" && item.interaction && item.decision) {
      return <PermissionDoneLine key={item.id} command={permissionTarget(item.interaction)} decision={item.decision}
        enter={entering(item.id)} />;
    }
    return null;
  };
  // A user message or a compaction marker stands between turns, never inside one.
  const standsAlone = (segment: Segment): segment is Extract<Segment, { type: "item" }> => (
    segment.type === "item" && (isUserText(segment.item) || segment.item.kind === "compaction")
  );
  const segmentId = (segment: Segment) => segment.type === "steps" ? segment.key : segment.item.id;
  type TurnEntry = { segment: Segment; index: number };
  const entryNode = (entry: TurnEntry) => <Fragment key={segmentId(entry.segment)}>
    {renderSegment(entry.segment, entry.index)}
  </Fragment>;
  // A finished turn folds its work before the answer into one line, so the answer stays in view;
  // a running one shows that line open from its first step, so nothing jumps when it ends.
  const renderTurnBody = (key: string, group: TurnEntry[]) => {
    const running = key === openKey || key === activeTurn;
    const settled = !running && closingSegment.has(key);
    const reply = settled || running ? lastAssistantOf(key) : undefined;
    const replyAt = reply && !narration.has(reply.id)
      ? group.findIndex(({ segment }) => segment.type === "item" && segment.item.id === reply.id) : -1;
    const process = group.slice(0, replyAt >= 0 ? replyAt : group.length);
    const folded = ({ segment }: TurnEntry) => segment.type === "steps"
      ? !segment.standalone : narration.has(segment.item.id);
    const steps = process.flatMap(({ segment }) => segment.type === "steps" && !segment.standalone ? segment.steps : []);
    if (!(settled || running) || !steps.length) return group.map(entryNode);
    // A short finished turn keeps the same rows without the line, so nothing remounts when it ends.
    const flat = !running && steps.length < PROCESS_FOLD_MIN_STEPS;
    return <>
      <TurnProcess key={`${key}:process`} steps={steps} running={running} flat={flat} entries={process.map((entry) => ({
        key: segmentId(entry.segment), node: renderSegment(entry.segment, entry.index), folds: folded(entry),
      }))} />
      {group.slice(process.length).map(entryNode)}
    </>;
  };
  const renderTurnGroups = () => {
    const nodes: ReactNode[] = [];
    const shown = new Set<string>();
    let index = 0;
    while (index < segments.length) {
      const segment = segments[index];
      if (standsAlone(segment)) {
        nodes.push(<Fragment key={segment.item.id}>{renderSegment(segment, index)}</Fragment>);
        index += 1;
        continue;
      }
      const key = segmentKey(segment) || `turn:${index}`;
      const group: Array<{ segment: Segment; index: number }> = [];
      while (index < segments.length) {
        const next = segments[index];
        if (standsAlone(next)) break;
        if ((segmentKey(next) || `turn:${index}`) !== key) break;
        group.push({ segment: next, index });
        index += 1;
      }
      const last = group[group.length - 1];
      // A message sent mid-turn splits the turn in two; each part needs a key of its own.
      const nodeKey = shown.has(key) ? `${key}:${segmentId(group[0].segment)}` : key;
      shown.add(key);
      nodes.push(<div className="turn" key={nodeKey}>
        {renderTurnBody(key, group)}
        {last ? footerAt(last.segment, last.index) : null}
      </div>);
    }
    return nodes;
  };
  const lastOutlineSessionRef = useRef<string | undefined>(state.session.session_id);
  useEffect(() => {
    if (lastOutlineSessionRef.current === state.session.session_id) return;
    lastOutlineSessionRef.current = state.session.session_id;
    setOutlinePinned(false);
  }, [state.session.session_id]);
  useEffect(() => {
    if (outlineCompact) setOutlinePinned(false);
  }, [outlineCompact]);
  const jump = <button type="button" className={`jump${stuck ? "" : " show"}`} aria-hidden={stuck || undefined}
    tabIndex={stuck ? -1 : undefined} onClick={toBottom}>
    <ArrowDown size={14} weight="bold" aria-hidden="true" />{tr("web.jump_bottom")}
  </button>;
  const foot = typeof children === "function" ? children(jump) : <>{jump}{children}</>;
  const fileMeta = useSessionFiles(state);
  const subagents = useSubagentView(state);
  return <FileContext.Provider value={fileMeta}><SubagentContext.Provider value={subagents}>
  <RevealCallContext.Provider value={reveal}>
  <LatestPlanContext.Provider value={latestPlan}>
  <div className="conversation-stage" ref={stageRef} data-compact={outlineCompact ? "true" : undefined}>
    <div
      className="conversation-stream"
      data-outline="ticks"
    >
    <div className="conversation-body">
    <div className="conversation-scroll-pane">
    <div className="conversation-scroll" ref={scroller} onScroll={onScroll}>
    <div className="conversation-main">
    <div className="timeline">
    <TimelineTOC {...toc} />
    {!timeline.length && !state.history.length && !state.active_turn
      && <p className="empty-small">{tr("web.empty_timeline")}</p>}
    {timeline.length > 0 ? <>
      {renderTurnGroups()}
      {pendingPrompt && <UserMessage text={pendingPrompt} userLabel={userLabel} timestamp={timestamp}
        tocId={activeTurn ? `${activeTurn}:user` : "pending-user"}
        enter={entering(activeTurn ? `user:${activeTurn}` : "pending-user")} />}
      {(liveSegments.length > 0 || liveText || awaitingReply) && <div className="turn">
        {liveSegments.length > 0 && <TurnProcess running steps={liveSteps} entries={liveSegments.map((segment) => ({
          key: segmentId(segment), folds: segment.type === "steps" && !segment.standalone,
          node: segment.type === "steps" && <StepGroup steps={segment.steps} live={turnRunning} thinkingId={thinkingId}
            sessionId={sessionId} entering={entering} />,
        }))} />}
        {liveText && <AssistantMessage text={liveText} streaming
          enter={entering(activeTurn ? `reply:${activeTurn}` : "live-reply")} />}
        {awaitingReply && <p className="empty-small working-indicator">{tr("web.working")}</p>}
      </div>}
    </> : <HistoryTurns state={state} />}
    {state.session.execution === "queued" && <p className="hint queue-reason" role="status">
      {tr("web.queued_reason", { reason: state.session.queue_reason || tr("web.queued_default") })}
    </p>}
    <UnplacedSubagents placed={spawnCallIds([...segments, ...liveSegments])} />
    {visibleNotices(state.notices).map((notice) => <div className="system-notice" role="status" key={notice.id}>
      {present(notice.code, notice.params, notice.text)}
    </div>)}
    {revealMissed && <p className="hint reveal-missed" role="status">{tr("web.reveal_call_missing")}</p>}
    {requestsTurn != null && sessionId && <RequestHistoryDialog sessionId={sessionId} turn={requestsTurn}
      onClose={() => setRequestsTurn(null)} />}
    </div>
    </div>
    </div>
    <ConversationOutline
      items={toc.items}
      activeId={toc.activeId}
      tickTops={toc.tickTops}
      scrollToHeading={toc.scrollToHeading}
      pinned={outlinePinned}
      onPin={setOutlinePinned}
    />
    </div>
    <div className="conversation-main conversation-main-foot">
    {foot}
    </div>
    </div>
    </div>
  </div></LatestPlanContext.Provider></RevealCallContext.Provider></SubagentContext.Provider></FileContext.Provider>;
}

import { ArrowDown, X } from "@phosphor-icons/react";
import { useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useT } from "../../i18n";
import { onPhone } from "../../transport";
import { WorksContext } from "../../app/useWorks";
import { SessionBlockDrawer } from "../cards/SessionBlockDrawer";
import { latestReview } from "../review/findings";
import { ReviewActionsContext } from "../review/ReviewActions";
import type { ViewState } from "../../types";
import { InteractionCard } from "../cards/InteractionCard";
import { MentionText } from "../cards/SentText";
import { FileContext } from "../code/openFile";
import { useSessionFiles } from "../code/useFileResolver";
import { RevealCallContext, type RevealCall } from "./StepGroup";
import { SubagentContext, useSubagentView } from "./subagentIndex";
import { useEntrance, useStickyScroll } from "./timelineHooks";
import { useRevealCall } from "./useRevealCall";
import type { QueueHolder } from "./QueueReason";
import { Transcript } from "./Transcript";
import { dropMessageEdit } from "../cards/messageEdit";
import { blockHistory, OfferContext, openOffer } from "./offer";
import type { MessageActions } from "./TurnBlock";
import { useStableActions, useStableHandler } from "./stable";
import { RequestHistoryDialog } from "../inspector/RequestHistoryDialog";
import { ConversationOutline } from "./ConversationOutline";
import { OUTLINE_DOCK_MIN_ITEMS, TimelineTOC, useTimelineTOC } from "./toc";
import { useQuoteReveal } from "../quote/quoteContext";
import type { QuoteSource } from "../quote/quotes";
import { sentText } from "../session/sentText";

export type { MessageActions } from "./TurnBlock";

export function InteractionDock({ sessionId, pending, respond, root, sendWithModifier = false }: {
  sessionId: string;
  root?: string;
  pending: ViewState["pending_interactions"];
  respond: (requestId: string, answer: unknown) => boolean | Promise<boolean>;
  sendWithModifier?: boolean;
}) {
  if (!pending.length) return null;
  return <div className="interaction-dock" aria-live="polite">
    {pending.map((item) => <InteractionCard key={item.request_id} sessionId={sessionId} interaction={item}
      respond={respond} root={root} sendWithModifier={sendWithModifier} />)}
  </div>;
}

export function QueuedCommands({ items, onCancel }: {
  items: ViewState["queued_commands"]; onCancel: (commandId: string) => void;
}) {
  const tr = useT();
  if (!items.length) return null;
  return <div className="queue">
    {items.map((item, index) => <div className="queue-item q-item" key={item.command_id}>
      <span className="q-tag">{tr("web.queue_n", { n: index + 1 })}</span>
      <span className="q-text"><MentionText text={sentText(item.prompt, item.quotes)} /></span>
      <button type="button" className="icon-button" onClick={() => onCancel(item.command_id)}
        aria-label={tr("web.remove_queued")}><X size={13} /></button>
    </div>)}
  </div>;
}

export function Timeline({
  state, userLabel, timestamp, children, revealCall, messageActions, onViewChanges, onSuggest, onAsk,
  restoreScroll = false,
  queuedBehind, followSeq = 0, quoteScope, empty,
}: {
  state: ViewState;
  /** The title of the session that this one waits for. */
  queuedBehind?: QueueHolder;
  restoreScroll?: boolean;
  /** Which conversation it is; text selected in it can be quoted. */
  quoteScope?: QuoteSource;
  /** Shown while nothing was said yet. */
  empty?: ReactNode;
  /** Incremented whenever the user sends or resends a message so the view follows it. */
  followSeq?: number;
  /** Opens the Changes view from a turn's summary line. */
  onViewChanges?: () => void;
  /** Puts a suggested follow-up into the composer. */
  onSuggest?: (text: string) => void;
  /** Adds a request to what is in the composer. */
  onAsk?: (text: string) => void;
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
  const { stuck, onScroll, toBottom, unpin } = useStickyScroll(scroller, {
    restore: restoreScroll,
    scrollKey: `wright.scroll.${state.session.session_id}`,
    followSeq,
    growth: {
      history: state.history.length,
      content: state.active_turn?.content,
      reasoning: state.active_turn?.reasoning,
      tools: state.active_turn?.tools.length,
      timeline: state.timeline?.length,
    },
  });
  const reveal = useQuoteReveal(scroller, quoteScope, state.session.session_id, revealCall ?? null);
  const revealMissed = useRevealCall(scroller, reveal);
  const timelineLength = state.timeline?.length ?? 0;
  const toc = useTimelineTOC(scroller, {
    sessionId: state.session.session_id,
    historyLength: state.history.length,
    activeContent: state.active_turn?.content,
    activeTurnId: state.active_turn?.turn_id,
    timelineLength,
  });
  const outlineCompact = toc.items.length < OUTLINE_DOCK_MIN_ITEMS;
  const entering = useEntrance(state.session.session_id);
  const stableActions = useStableActions(messageActions);
  // An edit left open belongs to the conversation that is no longer shown.
  useEffect(() => dropMessageEdit, []);
  const viewChanges = useStableHandler(onViewChanges);
  const suggest = useStableHandler(onSuggest);
  const ask = useStableHandler(onAsk);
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
  const lastReview = latestReview(state)?.callId;
  const reviewActions = useMemo(() => ({ view: viewChanges, ask, latest: lastReview }),
    [viewChanges, ask, lastReview]);
  const { answers } = useMemo(() => blockHistory(state.timeline ?? []), [state.timeline]);
  const openBoard = useContext(WorksContext)?.board?.[1];
  // The block whose details are open.
  const [block, setBlock] = useState("");
  const offer = {
    answers, open: openOffer(state), running: Boolean(state.active_turn) || state.session.execution === "running",
    work: state.session.work, wake: messageActions?.wake, show: onPhone() ? undefined : setBlock,
  };
  const fileMeta = useSessionFiles(state);
  const subagents = useSubagentView(state);
  return <FileContext.Provider value={fileMeta}><SubagentContext.Provider value={subagents}>
  <RevealCallContext.Provider value={reveal}><ReviewActionsContext.Provider value={reviewActions}>
  <OfferContext value={offer}>
  <div className="conversation-stage" ref={stageRef} data-compact={outlineCompact ? "true" : undefined}>
    <div
      className="conversation-stream"
      data-outline="ticks"
    >
    <div className="conversation-body">
    <div className="conversation-scroll-pane">
    <div
      className="conversation-scroll"
      data-at-end={stuck || undefined}
      data-quote-scope={quoteScope}
      data-quote-side={quoteScope === "side" ? state.session.session_id : undefined}
      ref={scroller}
      onScroll={onScroll}
      onClickCapture={(event) => {
        if (event.target instanceof HTMLElement && event.target.closest(".timeline button, .timeline summary")) {
          unpin();
        }
      }}
    >
    <div className="conversation-main">
    <div className="timeline">
    <TimelineTOC {...toc} />
    {!timelineLength && !state.history.length && !state.active_turn && state.session.execution !== "queued"
      && (empty ?? <p className="empty-small">{tr("web.empty_timeline")}</p>)}
    <Transcript state={state} userLabel={userLabel} timestamp={timestamp} entering={entering}
      messageActions={stableActions} onViewChanges={viewChanges} onSuggest={suggest}
      onViewRequests={setRequestsTurn} queuedBehind={queuedBehind} />
    {revealMissed && <p className="hint reveal-missed" role="status">{tr("web.reveal_call_missing")}</p>}
    {requestsTurn != null && <RequestHistoryDialog sessionId={state.session.session_id} turn={requestsTurn}
      onClose={() => setRequestsTurn(null)} />}
    {block && <SessionBlockDrawer id={block} sessionId={state.session.session_id}
      projectId={state.session.project_id ?? null}
      onChange={quoteScope === "main" && openBoard ? () => openBoard(true) : undefined} onClose={() => setBlock("")} />}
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
  </div></OfferContext>
  </ReviewActionsContext.Provider></RevealCallContext.Provider></SubagentContext.Provider></FileContext.Provider>;
}

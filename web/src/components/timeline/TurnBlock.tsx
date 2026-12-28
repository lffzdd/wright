import { Fragment, memo } from "react";
import { present, useT } from "../../i18n";
import type { TimelineItem } from "../../types";
import { AssistantMessage } from "../cards/Messages";
import { PermissionDoneLine, permissionTarget } from "../cards/PermissionRecord";
import { StepGroup } from "./StepGroup";
import type { Segment, Step } from "./steps";
import { TurnFooter } from "./TurnFooter";
import { PROCESS_FOLD_MIN_STEPS, TurnProcess } from "./TurnProcess";
import type { TurnSummary } from "./turnSummary";

/** Per-message actions; each takes the id of a persisted message. */
export type MessageActions = {
  regenerate: (userMessageId: string) => void;
  retry?: (userMessageId: string) => void;
  edit: (userMessageId: string, text: string) => void;
  fork?: (replyId: string) => void;
  /** Quotes a reply of the side conversation in the main one. */
  toMain?: (reply: string, id: string) => void;
  /** Keeps the question of a reply, to ask it again later. */
  keep?: (replyId: string) => void;
  modelSettings?: () => void;
  /** Opens a conversation that is only shown; returns the id to work with. */
  wake?: (sessionId: string) => Promise<string>;
};

export const persisted = (id: string) => /^msg_\d+$/.test(id);

export const segmentId = (segment: Segment) => segment.type === "steps" ? segment.key : segment.item.id;

export type TurnBlockProps = {
  turnKey: string;
  segments: Segment[];
  /** Which segments are text the model wrote on its way to more work, by position. */
  narrated: boolean[];
  /** Still open: the newest turn while one runs. */
  running: boolean;
  /** The turn has ended and this session shows where. */
  closed: boolean;
  /** The turn ends in this block, so its summary line goes here. */
  footer: boolean;
  /** Steps belong to the running turn. */
  live: boolean;
  latest: boolean;
  summary?: TurnSummary;
  /** The turn's last reply, which may sit in another block when a message split the turn. */
  reply?: TimelineItem;
  /** The prompt to resend for a new version of `reply`; set only where that is offered. */
  regenerateFrom?: string;
  /** The prompt to send again when this turn failed; set only where that is offered. */
  retryFrom?: string;
  /** Position among the user turns, counted from 0. */
  ordinal?: number;
  thinkingId?: string;
  sessionId?: string;
  actions?: MessageActions;
  entering: (key: string) => boolean;
  onViewChanges?: () => void;
  onSuggest?: (text: string) => void;
  onViewRequests: (ordinal: number) => void;
};

const OUTCOME_LABELS: Record<string, string> = { cancelled: "web.turn_cancelled", interrupted: "web.turn_interrupted" };

/** Failures that are put right under Settings > Models. */
const MODEL_SETUP = new Set([
  "error.key_missing", "error.key_or_sign_in_missing", "error.key_refused", "error.sign_in",
  "error.model_unknown", "error.model_unreachable",
]);

function TurnOutcome({ status, detail, enter, onRetry, onSettings }: {
  status?: string; detail?: string; enter?: boolean; onRetry?: () => void; onSettings?: () => void;
}) {
  const tr = useT();
  const label = tr(OUTCOME_LABELS[status ?? ""] ?? "web.turn_failed");
  return <div className={`turn-outcome ${status === "cancelled" ? status : "failed"}${enter ? " enter" : ""}`} role="status">
    <strong>{label}</strong>
    {detail && <span className="turn-outcome-detail">{detail}</span>}
    {(onRetry || onSettings) && <div className="turn-outcome-actions">
      {onSettings && <button type="button" className="button" onClick={onSettings}>{tr("web.open_model_settings")}</button>}
      {onRetry && <button type="button" className="button" onClick={onRetry}>{tr("web.retry")}</button>}
    </div>}
  </div>;
}

function TurnReply({ item, narration, turn }: { item: TimelineItem; narration: boolean; turn: TurnBlockProps }) {
  const { actions, entering, regenerateFrom, reply } = turn;
  // A settled turn's last reply hands its actions to the footer row.
  const hasFooter = turn.closed && turn.summary !== undefined;
  const canRegenerate = actions && regenerateFrom && item.id === reply?.id && !hasFooter;
  return <AssistantMessage contextId={`${item.id}:text`} text={item.text || ""}
    enter={entering(item.turn_id !== undefined ? `reply:${item.turn_id}` : item.id)}
    actionsInFooter={hasFooter && reply?.id === item.id}
    narration={narration}
    onRegenerate={canRegenerate ? () => actions.regenerate(regenerateFrom) : undefined}
    onToMain={actions?.toMain && (() => actions.toMain?.(item.text || "", item.id))}
    onKeep={actions?.keep && persisted(item.id) ? () => actions.keep?.(item.id) : undefined}
    onFork={actions?.fork && persisted(item.id) ? () => actions.fork?.(item.id) : undefined} />;
}

function TurnSegment({ segment, narration, turn }: { segment: Segment; narration: boolean; turn: TurnBlockProps }) {
  const { actions, entering, retryFrom } = turn;
  if (segment.type === "steps") {
    return <StepGroup steps={segment.steps} live={turn.live} thinkingId={turn.thinkingId}
      sessionId={turn.sessionId} entering={entering} />;
  }
  const item = segment.item;
  if (item.kind === "text") return <TurnReply item={item} narration={narration} turn={turn} />;
  if (item.kind === "status") {
    // The line below the turn says how it ended, except for a failure, which only this card tells.
    const saidBelow = turn.summary?.ended === item.status && item.status !== "failed";
    if (saidBelow && (!item.text || item.status === "interrupted")) return null;
    const canRetry = actions && retryFrom && item.status === "failed";
    return <TurnOutcome status={item.status} enter={entering(item.id)}
      onRetry={canRetry ? () => (actions.retry ?? actions.regenerate)(retryFrom) : undefined}
      onSettings={MODEL_SETUP.has(item.code ?? "") ? actions?.modelSettings : undefined}
      detail={present(item.code, item.params, item.text ?? "")} />;
  }
  if (item.kind === "approval" && item.interaction && item.decision) {
    return <PermissionDoneLine command={permissionTarget(item.interaction)} decision={item.decision}
      enter={entering(item.id)} />;
  }
  return null;
}

/**
 * A finished turn folds its work before the answer into one line, so the answer stays in view;
 * a running one shows that line open from its first step, so nothing jumps when it ends.
 */
function TurnBody({ turn }: { turn: TurnBlockProps }) {
  const { segments, narrated, running, closed, reply } = turn;
  const node = (segment: Segment, index: number) => (
    <TurnSegment segment={segment} narration={narrated[index]} turn={turn} />
  );
  const entry = (segment: Segment, index: number) => (
    <Fragment key={segmentId(segment)}>{node(segment, index)}</Fragment>
  );
  const replyAt = running || closed
    ? segments.findIndex((segment, index) => segment.type === "item" && segment.item.id === reply?.id && !narrated[index])
    : -1;
  const process = segments.slice(0, replyAt >= 0 ? replyAt : segments.length);
  const steps: Step[] = [];
  for (const segment of process) if (segment.type === "steps" && !segment.standalone) steps.push(...segment.steps);
  if (!(closed || running) || !steps.length) return <>{segments.map(entry)}</>;
  // A short finished turn keeps the same rows without the line, so nothing remounts when it ends.
  const flat = !running && steps.length < PROCESS_FOLD_MIN_STEPS;
  return <>
    <TurnProcess key={`${turn.turnKey}:process`} steps={steps} running={running} flat={flat}
      entries={process.map((segment, index) => ({
        key: segmentId(segment), node: node(segment, index),
        folds: segment.type === "steps" ? !segment.standalone : narrated[index],
      }))} />
    {segments.slice(process.length).map((segment, index) => entry(segment, process.length + index))}
  </>;
}

function sameList<T>(a: readonly T[], b: readonly T[], same: (x: T, y: T) => boolean = Object.is): boolean {
  return a === b || (a.length === b.length && a.every((value, index) => same(value, b[index])));
}

/** Segments are cut anew from the timeline on every event; what they show is their records. */
function sameSegment(a: Segment, b: Segment): boolean {
  if (a.type === "item" || b.type === "item") return a.type === "item" && b.type === "item" && a.item === b.item;
  return a.key === b.key && a.standalone === b.standalone && sameList(a.steps, b.steps, (x, y) => (
    x.key === y.key && x.item === y.item && x.tool === y.tool && x.turnId === y.turnId
  ));
}

function sameSummary(a?: TurnSummary, b?: TurnSummary): boolean {
  return a === b || JSON.stringify(a) === JSON.stringify(b);
}

const COMPARE: { [K in keyof TurnBlockProps]?: (a: TurnBlockProps, b: TurnBlockProps) => boolean } = {
  segments: (a, b) => sameList(a.segments, b.segments, sameSegment),
  narrated: (a, b) => sameList(a.narrated, b.narrated),
  summary: (a, b) => sameSummary(a.summary, b.summary),
};

export function sameTurn(a: TurnBlockProps, b: TurnBlockProps): boolean {
  const names = Object.keys({ ...a, ...b }) as Array<keyof TurnBlockProps>;
  return names.every((name) => Object.is(a[name], b[name]) || Boolean(COMPARE[name]?.(a, b)));
}

/**
 * One turn between two prompts. A long conversation holds hundreds of them, and only the
 * running one changes while text streams, so a turn renders again only when its own records do.
 */
export const TurnBlock = memo(function TurnBlock(turn: TurnBlockProps) {
  const { actions, entering, ordinal, regenerateFrom, reply, summary, turnKey } = turn;
  return <div className="turn">
    <TurnBody turn={turn} />
    {turn.footer && summary && <TurnFooter
      summary={summary}
      latest={turn.latest}
      enter={entering(`${turnKey}:footer`)}
      reply={reply?.text}
      onViewChanges={turn.onViewChanges}
      onSuggest={turn.onSuggest}
      onRegenerate={actions && regenerateFrom ? () => actions.regenerate(regenerateFrom) : undefined}
      onKeep={reply && actions?.keep && persisted(reply.id) ? () => actions.keep?.(reply.id) : undefined}
      onFork={reply && actions?.fork && persisted(reply.id) ? () => actions.fork?.(reply.id) : undefined}
      onToMain={reply && actions?.toMain && (() => actions.toMain?.(reply.text || "", reply.id))}
      onViewRequests={ordinal !== undefined ? () => turn.onViewRequests(ordinal) : undefined}
    />}
  </div>;
}, sameTurn);

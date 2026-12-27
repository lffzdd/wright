import { CaretLeft, CaretRight, SealCheck } from "@phosphor-icons/react";
import { useEffect, useEffectEvent, useMemo, useRef, useState, type ReactNode } from "react";
import { useT } from "../../i18n";
import type { ViewState } from "../../types";
import { FindingNote } from "./FindingNote";
import { fixRequest, latestReview, placeFindings, type Finding } from "./findings";
import { countText } from "./ReviewCard";
import { settle, showFinding, useReviewTarget, useSettled } from "./reviewStore";

/** The lists a finding's file is looked for in, one after the other. */
const LOOK_IN = ["git", "branch"] as const;
const ofSession = (id: string, sessionId: string) => id === sessionId || id.startsWith(`${sessionId}-side`);

/**
 * The open findings of a review in the list of changes: a bar that goes through them one by one, and a note at the
 * line of each. One whose file is in no list stands above the files.
 */
export function useReviewWalk({ sessionId, state, view, listed, onLook, onOpen, onFile, onAsk }: {
  sessionId: string;
  state: ViewState;
  view: string;
  /** Paths of the current list; null until it is there. */
  listed: string[] | null;
  onLook: (view: "git" | "branch") => void;
  /** Opens the diff of a listed file. */
  onOpen: (path: string) => void;
  onFile?: (path: string, line?: number) => void;
  onAsk?: (text: string) => void;
}) {
  const tr = useT();
  const { timeline, active_turn } = state;
  const latest = useMemo(() => latestReview({ timeline, active_turn }), [timeline, active_turn]);
  const asked = useReviewTarget();
  const target = asked && ofSession(asked.sessionId, sessionId) ? asked : null;
  // A review that came after the person looked at one takes its place.
  const chosen = target?.latest === latest?.callId ? target : null;
  const review = chosen?.review ?? latest;
  const settled = useSettled(review?.callId);
  const open = useMemo(() => (review?.findings ?? []).filter((finding) => !settled[finding.id]), [review, settled]);
  const at = chosen ? open.findIndex((finding) => finding.id === chosen.findingId) : -1;
  const current = at >= 0 ? open[at] : undefined;
  const request = current && chosen ? chosen.request : undefined;
  const [nowhere, setNowhere] = useState<number>();
  const missing = Boolean(current && nowhere === request && listed && !listed.includes(current.path));

  const looked = useRef<{ request?: number; views: string[] }>({ views: [] });
  const look = useEffectEvent(() => {
    if (!current || !listed) return;
    if (looked.current.request !== request) looked.current = { request, views: [] };
    if (listed.includes(current.path)) {
      if (!looked.current.views.includes("found")) { looked.current.views.push("found"); onOpen(current.path); }
      return;
    }
    looked.current.views.push(view);
    const next = LOOK_IN.find((item) => !looked.current.views.includes(item));
    if (next) onLook(next);
    else setNowhere(request);
  });
  const listKey = listed?.join("\n");
  useEffect(() => look(), [request, view, listKey]);

  const go = (step: number) => {
    if (!review || !open.length) return;
    const from = at < 0 && step < 0 ? 0 : at;
    showFinding(sessionId, review, open[(from + step + open.length) % open.length].id, latest?.callId);
  };
  const finish = (finding: Finding, how: "asked" | "dismissed") => {
    if (!review) return;
    if (how === "asked") onAsk?.(fixRequest([finding], tr("web.review.fix_request_one")));
    const rest = open.filter((item) => item.id !== finding.id);
    const next = open.slice(open.indexOf(finding) + 1).find(Boolean) ?? rest[0];
    settle(review.callId, [finding.id], how);
    // Only someone going through them one by one is taken to the next.
    if (next && current?.id === finding.id) showFinding(sessionId, review, next.id, latest?.callId);
  };
  const finishAll = (how: "asked" | "dismissed") => {
    if (!review) return;
    if (how === "asked") {
      onAsk?.(fixRequest(open, tr(open.length === 1 ? "web.review.fix_request_one" : "web.review.fix_request")));
    }
    settle(review.callId, open.map((finding) => finding.id), how);
  };
  type More = { changed?: boolean; withPlace?: boolean };
  const note = (finding: Finding, more: More = {}) => <FindingNote key={finding.id}
    finding={finding} current={current?.id === finding.id ? request : undefined} {...more}
    onFix={onAsk && (() => finish(finding, "asked"))} onDismiss={() => finish(finding, "dismissed")}
    onOpen={onFile && (() => onFile(finding.path, finding.line ?? undefined))} />;

  /** The notes of one file: those above its diff, and those under a line of it. */
  const notesFor = (path: string, patch: string | undefined): {
    above: ReactNode; under?: (index: number) => ReactNode;
  } => {
    const mine = open.filter((finding) => finding.path === path);
    if (!mine.length) return { above: null };
    const { at: places, above, changed } = placeFindings(mine, patch ?? "");
    return {
      above: patch === undefined ? null
        : above.map((finding) => note(finding, { withPlace: true, changed: changed.has(finding.id) })),
      under: places.size ? (index) => places.get(index)?.map((finding) => note(finding)) : undefined,
    };
  };

  const bar = open.length > 0 && <section className="review-bar" aria-label={tr("web.review.title")}>
    <SealCheck size={14} aria-hidden="true" />
    <span className="grow">{countText(open.length, tr)}</span>
    <button type="button" className="icon-button sm" aria-label={tr("web.review.previous")}
      title={tr("web.review.previous")} onClick={() => go(-1)}><CaretLeft size={13} /></button>
    <span className="review-position">{at >= 0 ? at + 1 : "–"}/{open.length}</span>
    <button type="button" className="icon-button sm" aria-label={tr("web.review.next")}
      title={tr("web.review.next")} onClick={() => go(1)}><CaretRight size={13} /></button>
    {onAsk && <button type="button" className="button sm outline" onClick={() => finishAll("asked")}>
      {tr("web.review.fix_all")}</button>}
    <button type="button" className="button sm ghost" onClick={() => finishAll("dismissed")}>
      {tr("web.review.dismiss_all")}</button>
  </section>;
  /** The one that is looked at, when its file is in no list. */
  const elsewhere = missing && current ? note(current, { withPlace: true }) : null;
  return { bar, elsewhere, notesFor };
}

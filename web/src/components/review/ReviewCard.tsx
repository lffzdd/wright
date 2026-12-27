import { CaretRight, Check, SealCheck } from "@phosphor-icons/react";
import { useContext } from "react";
import { useT } from "../../i18n";
import { MarkdownContent } from "../code/Markdown";
import { fixRequest, placeOf, type Finding } from "./findings";
import { ReviewActionsContext } from "./ReviewActions";
import { settle, showFinding, useSettled } from "./reviewStore";
import { SeverityTag } from "./SeverityTag";

/** What a review found, in the conversation. Each finding opens here, or at its line in the changes. */
export function ReviewCard({ callId, findings, sessionId, enter }: {
  callId: string; findings: Finding[]; sessionId?: string; enter?: boolean;
}) {
  const tr = useT();
  const { view, ask, latest } = useContext(ReviewActionsContext);
  const settled = useSettled(callId);
  const open = findings.filter((finding) => !settled[finding.id]);
  const show = view && sessionId ? (finding: Finding) => {
    // Looking at one that was set aside takes it up again.
    if (settled[finding.id]) settle(callId, [finding.id], null);
    showFinding(sessionId, { callId, findings }, finding.id, latest);
    view();
  } : undefined;
  const fixAll = () => {
    ask?.(fixRequest(open, tr(open.length === 1 ? "web.review.fix_request_one" : "web.review.fix_request")));
    settle(callId, open.map((finding) => finding.id), "asked");
  };
  return <div className={`tl-indent${enter ? " enter" : ""}`} data-call-id={callId}>
    <section className="review-card" aria-label={tr("web.review.title")}>
      <div className="review-card-head">
        <SealCheck size={15} aria-hidden="true" />
        <b>{tr("web.review.title")}</b>
        <span className="review-count">{countText(findings.length, tr)}</span>
        {open.length > 0 && <span className="review-card-actions">
          {show && <button type="button" className="button sm outline" onClick={() => show(open[0])}>
            {tr("web.review.walk")}</button>}
          {ask && <button type="button" className="button sm outline" onClick={fixAll}>{tr("web.review.fix_all")}</button>}
        </span>}
      </div>
      {findings.length > 0 && <ul>{findings.map((finding) => <li key={finding.id} data-settled={settled[finding.id]}>
        <details>
          <summary>
            <CaretRight className="chev" size={12} aria-hidden="true" />
            <SeverityTag severity={finding.severity} />
            <span className="review-row-title">{finding.title}</span>
            {settled[finding.id] && <span className="review-row-state"><Check size={12} aria-hidden="true" />
              {tr(`web.review.${settled[finding.id]}`)}</span>}
          </summary>
          <div className="finding-body"><MarkdownContent content={finding.body} /></div>
        </details>
        {show ? <button type="button" className="text-button mono review-row-place" title={tr("web.review.show")}
          onClick={() => show(finding)}><bdi>{placeOf(finding)}</bdi></button>
          : <span className="mono review-row-place"><bdi>{placeOf(finding)}</bdi></span>}
      </li>)}</ul>}
    </section>
  </div>;
}

export function countText(count: number, tr: ReturnType<typeof useT>): string {
  if (!count) return tr("web.review.none");
  return tr(count === 1 ? "web.review.count_one" : "web.review.count", { count });
}

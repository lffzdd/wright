import { useEffect, useRef } from "react";
import { useT } from "../../i18n";
import { MarkdownContent } from "../code/Markdown";
import { placeOf, type Finding } from "./findings";
import { SeverityTag } from "./SeverityTag";

/** One finding of a review, at its line in a diff. */
export function FindingNote({ finding, current, changed, withPlace, onFix, onDismiss, onOpen }: {
  finding: Finding;
  /** Set while the person looks at this one; a new number brings it into view again. */
  current?: number;
  /** Its line has another text now. */
  changed?: boolean;
  /** Names the place, where the note does not stand at its line. */
  withPlace?: boolean;
  onFix?: () => void;
  onDismiss: () => void;
  onOpen?: () => void;
}) {
  const tr = useT();
  const box = useRef<HTMLElement>(null);
  useEffect(() => {
    if (current !== undefined) box.current?.scrollIntoView?.({ block: "center" });
  }, [current]);
  return <article ref={box} className={`finding${current === undefined ? "" : " current"}`} aria-label={finding.title}
    data-severity={finding.severity}>
    <div className="finding-head">
      <SeverityTag severity={finding.severity} />
      <b>{finding.title}</b>
    </div>
    {withPlace && (onOpen
      ? <button type="button" className="text-button mono finding-place" onClick={onOpen}>{placeOf(finding)}</button>
      : <span className="mono finding-place">{placeOf(finding)}</span>)}
    {changed && <p className="hint">{tr("web.review.changed")}</p>}
    <div className="finding-body"><MarkdownContent content={finding.body} /></div>
    <div className="finding-actions">
      {onFix && <button type="button" className="button sm outline" onClick={onFix}>{tr("web.review.fix")}</button>}
      <button type="button" className="button sm ghost" onClick={onDismiss}>{tr("web.review.dismiss")}</button>
    </div>
  </article>;
}

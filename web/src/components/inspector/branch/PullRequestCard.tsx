import { ArrowSquareOut, CheckCircle, CircleDashed, GitPullRequest, MinusCircle, XCircle } from "@phosphor-icons/react";
import type { ReactNode } from "react";
import { useT } from "../../../i18n";
import { MarkdownContent } from "../../code/Markdown";
import { ChangeFold } from "../ChangeFold";
import type { PullRequest, PullRequestCheck } from "./branchApi";

const ICONS = { passed: CheckCircle, failed: XCircle, running: CircleDashed, skipped: MinusCircle };
/** What needs a look comes first. */
const ORDER: PullRequestCheck["state"][] = ["failed", "running", "passed", "skipped"];

function Out({ url, children }: { url: string; children: ReactNode }) {
  return url ? <a href={url} target="_blank" rel="noreferrer">{children}</a> : <span>{children}</span>;
}

/** The pull request of the branch: how its checks went and what was said about it. */
export function PullRequestCard({ value, onFix, onAnswer, onResolve, disabled, children }: {
  value: PullRequest;
  /** Hands the failed checks to the agent; absent where nothing can be sent. */
  onFix?: () => void;
  onAnswer?: () => void;
  onResolve: (thread: string) => void;
  disabled: boolean;
  children?: ReactNode;
}) {
  const tr = useT();
  const count = (state: PullRequestCheck["state"]) => value.checks.filter((check) => check.state === state).length;
  const counts = ORDER.filter((state) => count(state) > 0);
  const kind = value.state === "open" && value.draft ? "draft" : value.state;
  const open = value.state === "open";
  return <section className="branch-pr" aria-label={tr("web.branch.pr", { number: value.number })}>
    <div className="branch-pr-head">
      <GitPullRequest size={15} aria-hidden="true" />
      <a className="branch-pr-title" href={value.url} target="_blank" rel="noreferrer" title={value.title}>
        <span>{value.title}</span><small>#{value.number}</small><ArrowSquareOut size={12} aria-hidden="true" /></a>
      <span className={`branch-pr-state ${kind}`}>{tr(`web.branch.state.${kind}`)}</span>
    </div>
    {value.checks.length > 0 && <div className="branch-pr-row">
      <ChangeFold className="branch-fold" title={<span className="branch-counts">
        {counts.map((state) => <span key={state} className={`check-${state}`}>
          {tr(`web.branch.checks.${state}`, { count: count(state) })}</span>)}</span>}>
        <ul>{ORDER.flatMap((state) => value.checks.filter((check) => check.state === state)).map((check) => {
          const Icon = ICONS[check.state];
          return <li key={check.name} className={`check-${check.state}`}>
            <Icon size={14} weight="fill" aria-label={tr(`web.branch.check.${check.state}`)} />
            <Out url={check.url}>{check.name}</Out></li>;
        })}</ul>
      </ChangeFold>
      {open && onFix && count("failed") > 0 && <button type="button" className="button sm outline" disabled={disabled}
        onClick={onFix}>{tr("web.branch.fix")}</button>}
    </div>}
    {value.remarks.length > 0 && <div className="branch-pr-row">
      <ChangeFold className="branch-fold"
        title={tr(value.remarks.length === 1 ? "web.branch.comment_one" : "web.branch.comments", { count: value.remarks.length })}>
        <ul>{value.remarks.map((remark, index) => <li key={remark.url || index} className="branch-remark">
          <div className="branch-remark-head">
            <Out url={remark.url}>{remark.author}{remark.path && <code>{remark.path}{remark.line ? `:${remark.line}` : ""}</code>}</Out>
            {open && remark.thread && <button type="button" className="text-button" disabled={disabled}
              onClick={() => onResolve(remark.thread!)}>{tr("web.branch.resolved")}</button>}
          </div>
          <div className="branch-remark-text"><MarkdownContent content={remark.text} /></div></li>)}</ul>
      </ChangeFold>
      {open && onAnswer && <button type="button" className="button sm outline" disabled={disabled}
        onClick={onAnswer}>{tr("web.branch.answer")}</button>}
    </div>}
    {children}
  </section>;
}

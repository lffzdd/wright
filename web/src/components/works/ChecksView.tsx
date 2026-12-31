import { shortTokens } from "../../blocks";
import { useT } from "../../i18n";
import type { CheckAnswer, Work, WorkCheck, WorkChecks } from "../../types";
import { MarkdownContent } from "../code/Markdown";
import { Icon } from "../ui/Icon";
import { MenuButton } from "../ui/Menu";
import { CheckFiles } from "./CheckFiles";
import { answerChanges, isStale, sharedChanges } from "./checkChanges";
import type { WorkChecksState } from "./useWorkChecks";
import { Tag } from "../ui/Tag";

const newest = (check: WorkCheck) => check.latest ?? check.base;

/** What asking all of them again takes, going by the last time; 0 when one was never counted. */
function expected(checks: WorkCheck[]): number {
  const counts = checks.map((check) => check.latest?.tokens ?? check.base?.tokens ?? 0);
  return counts.every(Boolean) ? counts.reduce((sum, count) => sum + count, 0) : 0;
}

/** Test questions with the answers before and after a change, side by side. The person says which is better. */
export function ChecksView({ checks, view, work }: { checks: WorkChecksState; view: WorkChecks; work: Work }) {
  const tr = useT();
  const tokens = expected(view.checks);
  const stale = view.checks.some((check) => { const last = newest(check); return last && isStale(last, view.made); });
  const shared = sharedChanges(view.checks, tr);
  return <div className="checks">
    <div className="checks-bar">
      <span className="hint" role="status">{stale && !checks.running && tr("web.check.stale")}</span>
      {checks.running
        ? <button type="button" className="button" onClick={checks.stop}>{tr("web.check.stop")}</button>
        : <button type="button" className={stale ? "button primary" : "button"} onClick={() => checks.run()}
          data-tip={tr("web.check.run_tip")}>
          {tokens ? tr("web.check.run_cost", { tokens: shortTokens(tokens) }) : tr("web.check.run")}</button>}
    </div>
    {checks.error && <p className="form-error" role="alert">{checks.error}</p>}
    <Changes changes={shared} />
    <ul>{view.checks.map((check) => <CheckCard key={`${work.id}-${check.id}`} check={check} checks={checks}
      project={view.project} told={shared.length > 0} />)}</ul>
  </div>;
}

function Changes({ changes }: { changes: string[] }) {
  if (!changes.length) return null;
  return <p className="check-changes">{changes.map((text) => <Tag key={text}>{text}</Tag>)}</p>;
}

function CheckCard({ check, checks, project, told }: {
  check: WorkCheck; checks: WorkChecksState; project: string;
  /** What changed stands above all of them already. */
  told: boolean;
}) {
  const tr = useT();
  const { base, latest, state } = check;
  const changes = !told && base && latest ? answerChanges(base, latest, tr) : [];
  return <li className="check-card" aria-busy={Boolean(state)}>
    <header>
      <p>{check.prompt}</p>
      {state && <span className="hint" role="status">{tr(`web.check.${state}`)}</span>}
      {latest && !state && <button type="button" className="text-button" data-tip={tr("web.check.accept_tip")}
        onClick={() => checks.accept(check.id)}>{tr("web.check.accept")}</button>}
      <MenuButton label={tr("web.check.more")} items={[
        { label: tr("web.check.run_one"), icon: <Icon name="retry" size={14} />, disabled: Boolean(state),
          onSelect: () => checks.run([check.id]) },
        { label: tr("web.check.remove"), icon: <Icon name="trash" size={14} />, danger: true,
          onSelect: () => checks.remove(check.id) },
      ]}><Icon name="dots" size={16} /></MenuButton>
    </header>
    <Changes changes={changes} />
    {check.error && !state && <p className="form-error">{tr("web.check.failed", { reason: check.error })}</p>}
    {!base && !state && !check.error && <p className="hint">{tr("web.check.none")}</p>}
    {base && <div className={latest ? "check-answers two" : "check-answers"}>
      <Answer answer={base} label={tr(latest ? "web.check.before" : "web.check.only")} project={project} />
      {latest && <Answer answer={latest} label={tr("web.check.now")} project={project} />}
    </div>}
  </li>;
}

function Answer({ answer, label, project }: { answer: CheckAnswer; label: string; project: string }) {
  const tr = useT();
  const what = answer.refused.map(({ tool, subject }) => subject || tool).join(", ");
  const elsewhere = answer.project && answer.project !== project;
  return <section aria-label={label}>
    <h3><span>{label}{elsewhere && ` · ${tr("web.check.project", { name: answer.project })}`}</span>
      {answer.tokens != null && <span data-tip={tr("web.check.tokens_tip", {
        count: answer.tokens.toLocaleString(), model: answer.model,
      })}>{shortTokens(answer.tokens)}</span>}</h3>
    <div className="check-text"><MarkdownContent content={answer.text} /></div>
    <CheckFiles changes={answer.changes ?? []} />
    {answer.read_only && <p className="hint">{tr(`web.check.read_only.${answer.read_only}`)}</p>}
    {what && <p className="hint" data-tip={tr("web.check.not_done_tip")}>{tr("web.check.not_done", { what })}</p>}
  </section>;
}

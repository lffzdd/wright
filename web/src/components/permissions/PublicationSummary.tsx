import type { ReactNode } from "react";
import { useT } from "../../i18n";
import type { Publication } from "../../types";

/** Everything a push or pull request sends, whole: the person approves exactly this. */
export function PublicationSummary({ publication }: { publication: Publication }) {
  const tr = useT();
  const row = (name: string, value: ReactNode) => <>
    <dt>{tr(`permission.publication.${name}`)}</dt><dd>{value}</dd>
  </>;
  const hidden = publication.commit_count - publication.commits.length;
  const request = publication.kind === "pull_request";
  return <div className="approval-publication">
    <dl>
      {request && row("title", <strong>{publication.title}</strong>)}
      {request && row("repository", <code>{publication.repository}</code>)}
      {request && row("base", <code>{publication.base}</code>)}
      {request && row("head", <code>{publication.head}</code>)}
      {row("remote", <>
        <code>{publication.remote}</code> → <code>{publication.url}</code>
        {publication.configured_url && <p className="approval-warn">
          {tr("permission.publication.rewritten", { url: publication.configured_url })}
        </p>}
      </>)}
      {row("branch", <>
        <code>{publication.branch}</code>
        {publication.new_branch && ` (${tr("permission.publication.new_branch")})`}
      </>)}
      {row("commit", <code>{publication.commit}</code>)}
      {row("commits", <>
        {publication.commit_count}
        <ul>
          {publication.commits.map((item) => <li key={item.sha}>
            <code>{item.sha.slice(0, 10)}</code> {item.subject}
          </li>)}
          {hidden > 0 && <li>{tr("permission.publication.more", { count: hidden })}</li>}
        </ul>
      </>)}
      {request && row("body", <pre>{publication.body || tr("permission.publication.no_body")}</pre>)}
    </dl>
    {request && publication.draft && <p className="hint">{tr("permission.publication.draft")}</p>}
    <p className="hint">{tr(`permission.publication.note_${publication.kind}`)}</p>
  </div>;
}

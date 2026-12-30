import { GitCommit, GitPullRequest } from "@phosphor-icons/react";
import { api } from "../../../api";
import { getLocale, useT } from "../../../i18n";
import { MarkdownContent } from "../../code/Markdown";
import { confirmDialog } from "../../ui/dialogs";
import { statusLabel } from "../shared";
import { DetailPage } from "./DetailPage";
import { unfinished } from "./episodePeriods";
import { linkLabel, spaceName } from "./labels";
import type { Episode, MemorySnapshot, RunAction } from "./types";

export function EpisodeDetail({ projectId, episode, data, run, onBack, openSession }: {
  projectId: string; episode: Episode; data: MemorySnapshot; run: RunAction;
  onBack: () => void; openSession?: (id: string) => void;
}) {
  const tr = useT();
  const commits = episode.links.commits ?? [];
  const prs = episode.links.prs ?? [];
  const forget = async () => {
    const sure = await confirmDialog({
      title: tr("web.memory.episode.forget_confirm"), message: episode.goal, confirmLabel: tr("web.memory.fact.forget"), danger: true,
    });
    if (sure) await run(() => api.forgetMemory(projectId, episode.id));
  };
  return <DetailPage kind="episodes" id={episode.id} projectId={projectId} data={data} run={run} onBack={onBack} actions={<>
    {episode.session_id && openSession && <button type="button" className="button"
      onClick={() => openSession(episode.session_id)}>{tr("web.memory.detail.open_session")}</button>}
    <button type="button" className="button" onClick={() => { void forget(); }}>{tr("web.memory.fact.forget")}</button>
  </>}>
    <div className="mem-words"><MarkdownContent content={episode.goal || episode.id} /></div>
    <dl className="mem-facts">
      <dt>{tr("web.memory.field.status")}</dt>
      <dd><span className={`mem-status ${unfinished(episode) ? "" : "ok"}`}>{statusLabel(tr, episode.status)}</span></dd>
      <dt>{tr("web.memory.fact.timeline")}</dt>
      <dd>{new Date(episode.created_at).toLocaleString(getLocale(), { dateStyle: "medium", timeStyle: "short" })}</dd>
      {episode.space_id && <><dt>{tr("web.memory.field.space_id")}</dt><dd>{spaceName(tr, episode.space_id, data.spaces)}</dd></>}
      {episode.lessons.length > 0 && <><dt>{tr("web.memory.episode.lesson")}</dt>
        <dd><ul className="mem-lessons">{episode.lessons.map((lesson) => <li key={lesson.lesson}>
          <p>{lesson.lesson}</p>
          {lesson.applies_when && <small>{tr("web.memory.episode.applies", { when: lesson.applies_when })}</small>}
        </li>)}</ul></dd></>}
      {commits.length + prs.length > 0 && <><dt>{tr("web.memory.episode.links")}</dt>
        <dd className="mem-markers">
          {prs.map((url) => <a key={url} href={url} target="_blank" rel="noreferrer" className="mem-link">
            <GitPullRequest size={12} />{linkLabel("prs", url)}</a>)}
          {commits.map((sha) => <span key={sha} className="mem-link" title={sha}><GitCommit size={12} />{linkLabel("commits", sha)}</span>)}
        </dd></>}
    </dl>
    {episode.outcome && <section className="mem-group">
      <header className="mem-group-head"><h3>{tr("web.memory.field.outcome")}</h3>
        {episode.compacted && <span className="mem-flag" data-tip={tr("web.memory.episode.compacted_hint")}>{tr("web.memory.episode.compacted")}</span>}</header>
      <div className="mem-outcome"><MarkdownContent content={episode.outcome} /></div>
    </section>}
  </DetailPage>;
}

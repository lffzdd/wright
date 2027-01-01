import { X } from "@phosphor-icons/react";
import type { ScheduledRuns } from "../../app/useScheduledRuns";
import { useT } from "../../i18n";
import { RunRow } from "./RunRow";

/** So many are named; the page of the schedules has the rest. */
const SHOWN = 3;

/** In the sidebar, only while there is something: the scheduled run on screen, and those nobody has seen. */
export function WorkNews({ runs, onMore }: { runs: ScheduledRuns; onMore: () => void }) {
  const tr = useT();
  const unseen = runs.schedules.flatMap(({ id, name, work, news }) => (news ? [{ id, name, work, news }] : []));
  // What went wrong comes first.
  unseen.sort((a, b) => Number(a.news.kind === "done") - Number(b.news.kind === "done"));
  if (!unseen.length && !runs.onScreen?.onlySeen) return null;
  return <section className="sb-section" aria-label={tr("web.schedules")}>
    <div className="sb-group">{tr("web.schedules")}</div>
    <RunRow onScreen={runs.onScreen} />
    {unseen.slice(0, SHOWN).map(({ id, name, work, news }) => {
      const often = news.count > 1 ? tr("web.work.news_count", { count: news.count }) : "";
      const refused = news.refused ? tr("web.work.recent_refused", { count: news.refused }) : undefined;
      return <div key={id} className="work-news" data-kind={news.kind}>
        <button type="button" title={news.error || refused || news.question} onClick={() => { void runs.open(work, news); }}>
          <span>{name}</span><em>{tr(`web.work.news_${news.kind}`)}{often}</em>
        </button>
        <button type="button" className="icon-button" onClick={() => runs.see(news.run_id)}
          aria-label={tr("web.work.news_dismiss", { name })} data-tip={tr("web.work.news_seen")}><X size={11} /></button>
      </div>;
    })}
    {unseen.length > SHOWN && <button type="button" className="work-news-more" onClick={onMore}>
      {tr("web.work.news_more", { count: unseen.length - SHOWN })}</button>}
  </section>;
}

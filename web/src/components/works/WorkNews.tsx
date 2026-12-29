import { X } from "@phosphor-icons/react";
import type { ScheduledRuns } from "../../app/useScheduledRuns";
import { useT } from "../../i18n";
import type { Work } from "../../types";

/** So many are named under a work; its front page has the rest. */
const SHOWN = 2;

/** Whether a work did something by itself that nobody has seen. */
export const hasNews = (runs: ScheduledRuns, work: string) => (
  runs.schedules.some((row) => row.work === work && row.news)
);

/** Under a work in the sidebar: its schedules that went wrong, each one click from the run. */
export function WorkNews({ work, runs, onStart }: { work: Work; runs: ScheduledRuns; onStart: () => void }) {
  const tr = useT();
  const wrong = runs.schedules.flatMap(({ id, name, work: by, news }) => (
    by === work.id && news && news.kind !== "done" ? [{ id, name, news }] : []
  ));
  return <>
    {wrong.slice(0, SHOWN).map(({ id, name, news }) => {
      const label = tr(`web.work.news_${news.kind}`);
      const often = news.count > 1 ? tr("web.work.news_count", { count: news.count }) : "";
      const reason = news.error || tr("web.work.recent_refused", { count: news.refused });
      return <div key={id} className="work-news" data-kind={news.kind}>
        <button type="button" title={reason} onClick={() => { void runs.open(work.id, news); }}>
          <span>{name}</span><em>{label}{often}</em>
        </button>
        <button type="button" className="icon-button" onClick={() => runs.see(news.run_id)}
          aria-label={tr("web.work.news_dismiss", { name })} data-tip={tr("web.work.news_seen")}><X size={11} /></button>
      </div>;
    })}
    {wrong.length > SHOWN && <button type="button" className="work-news-more" onClick={onStart}>
      {tr("web.work.news_more", { count: wrong.length - SHOWN })}</button>}
  </>;
}

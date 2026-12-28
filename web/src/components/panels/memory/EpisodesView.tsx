import { useState } from "react";
import { CaretDown, CaretRight } from "@phosphor-icons/react";
import { useT } from "../../../i18n";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { statusLabel } from "../shared";
import {
  monthTitle, passes, periodsOf, timeIn, unfinished, type EpisodeFilter, type Period,
} from "./episodePeriods";
import { matches, plainText } from "./labels";
import type { Episode } from "./types";

const PAGE = 20;
const FILTERS: EpisodeFilter[] = ["all", "unfinished", "lessons"];

/** What was done, as a timeline. Older weeks and months stay folded, so the page has an end. */
export function EpisodesView({ episodes, query, onOpen }: {
  episodes: Episode[]; query: string; onOpen: (id: string) => void;
}) {
  const tr = useT();
  const [filter, setFilter] = useState<EpisodeFilter>("all");
  if (!episodes.length) {
    return <div className="mem-view" role="tabpanel"><div className="mem-empty">
      <p className="mem-empty-title">{tr("web.memory.empty.episodes")}</p>
      <p className="hint">{tr("web.memory.empty.episodes_hint")}</p>
    </div></div>;
  }
  const narrowed = Boolean(query.trim()) || filter !== "all";
  const visible = episodes.filter((item) => {
    const lessons = item.lessons.flatMap((lesson) => [lesson.lesson, lesson.applies_when]);
    return passes(item, filter) && matches(query, item.goal, item.outcome, ...lessons);
  });
  return <div className="mem-view" role="tabpanel">
    <div className="mem-filters">
      <SegmentedControl ariaLabel={tr("web.memory.filter.episodes")} value={filter} onChange={setFilter}
        options={FILTERS.map((value) => ({ value, label: tr(`web.memory.filter.episodes.${value}`) }))} />
    </div>
    {!visible.length && <div className="mem-empty"><p className="mem-empty-title">{tr("web.memory.empty.no_match")}</p></div>}
    <div className="mem-periods">
      {periodsOf(visible).map((period, index) => <PeriodGroup key={`${period.key} ${narrowed}`} period={period} onOpen={onOpen}
        initiallyOpen={narrowed || index === 0 || period.kind === "today" || period.kind === "yesterday"} />)}
    </div>
  </div>;
}

function PeriodGroup({ period, initiallyOpen, onOpen }: {
  period: Period; initiallyOpen: boolean; onOpen: (id: string) => void;
}) {
  const tr = useT();
  const [open, setOpen] = useState(initiallyOpen);
  const [shown, setShown] = useState(PAGE);
  const title = period.kind === "month" ? monthTitle(period.at) : tr(`web.memory.period.${period.kind}`);
  const left = period.items.length - shown;
  return <section className="mem-period" aria-label={title}>
    <button type="button" className="mem-period-head" aria-expanded={open} onClick={() => setOpen(!open)}>
      {open ? <CaretDown size={12} /> : <CaretRight size={12} />}{title}<span className="mem-count">{period.items.length}</span>
    </button>
    {open && <ol className="mem-timeline">
      {period.items.slice(0, shown).map((item) => <EpisodeRow key={item.id} episode={item}
        time={timeIn(period.kind, item.created_at)} onOpen={() => onOpen(item.id)} />)}
    </ol>}
    {open && left > 0 && <button type="button" className="text-button mem-more" onClick={() => setShown(shown + PAGE)}>
      {tr("web.memory.show_more", { count: Math.min(left, PAGE) })}
    </button>}
  </section>;
}

function EpisodeRow({ episode, time, onOpen }: { episode: Episode; time: string; onOpen: () => void }) {
  const tr = useT();
  const open = unfinished(episode);
  return <li className="mem-episode">
    <span className={`mem-dot ${open ? "warning" : "ok"}`} aria-hidden="true" />
    <button type="button" className="mem-episode-main" onClick={onOpen}>
      <span className="mem-episode-head">
        <b>{plainText(episode.goal) || episode.id}</b>
        {open && <span className="mem-status">{statusLabel(tr, episode.status)}</span>}
        <span className="mem-dim">{time}</span>
      </span>
      {episode.outcome && <span className="mem-episode-outcome">{plainText(episode.outcome)}</span>}
    </button>
  </li>;
}

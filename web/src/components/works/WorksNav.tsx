import { Fragment, useRef, useState } from "react";
import type { ScheduledRuns } from "../../app/useScheduledRuns";
import { recentWorks } from "../../app/useWorks";
import { CaretRight, FileArrowDown, Plus, SlidersHorizontal } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { MenuButton } from "../ui/Menu";
import { WorkIcon } from "./WorkIcon";
import { RunRow } from "./RunRow";
import { hasNews, WorkNews } from "./WorkNews";

/** So many are listed; the rest wait behind a line, so that they do not push the conversations away. */
const SHOWN = 6;

/** The ones used last, the one on screen and those with news, in the order that they always have. */
export function shortList(
  works: Work[], current: string, recent: string[], news: (id: string) => boolean = () => false,
): Work[] {
  if (works.length <= SHOWN) return works;
  const rank = (id: string) => (recent.includes(id) ? recent.indexOf(id) : recent.length);
  const shown = (id: string) => (id === current || news(id) ? -1 : rank(id));
  const first = [...works].sort((a, b) => shown(a.id) - shown(b.id));
  const kept = new Set(first.slice(0, SHOWN).map(({ id }) => id));
  return works.filter(({ id }) => kept.has(id) || news(id));
}

/** The works at the top of the sidebar: one click starts a conversation, the button beside it opens the workbench. */
export function WorksNav({ works, current, runs, onStart, onEdit, onNew, onImport }: {
  works: Work[];
  /** The work whose front or workbench shows; empty while a conversation does. */
  current: string;
  runs: ScheduledRuns;
  onStart: (id: string) => void;
  /** Missing where nothing can be put together, such as on a phone. */
  onEdit?: (id: string) => void;
  onNew?: () => void;
  onImport?: (file: File) => Promise<void>;
}) {
  const tr = useT();
  const [all, setAll] = useState(false);
  const onScreen = (id: string) => Boolean(runs.onScreen?.onlySeen && runs.onScreen.work === id);
  const listed = all ? works : shortList(works, current, recentWorks(), (id) => hasNews(runs, id) || onScreen(id));
  const picker = useRef<HTMLInputElement>(null);
  return <section className="sb-section works-nav" aria-label={tr("web.works")}>
    <div className="sb-group works-head"><span>{tr("web.works")}</span>
      {onNew && <MenuButton label={tr("web.work.new")} items={[
        { label: tr("web.work.new"), icon: <Plus size={14} />, onSelect: onNew },
        { label: tr("web.work.import"), icon: <FileArrowDown size={14} />, onSelect: () => picker.current?.click() },
      ]}><Plus size={13} /></MenuButton>}
      {onImport && <input ref={picker} type="file" accept=".md,text/markdown" hidden onChange={(event) => {
        const file = event.target.files?.[0];
        event.target.value = "";
        if (file) void onImport(file);
      }} />}
    </div>
    {listed.map((work) => <Fragment key={work.id}><div className={`work-row${work.id === current ? " selected" : ""}`}>
      <button type="button" className="work-start" aria-current={work.id === current ? "page" : undefined}
        title={work.description || undefined} onClick={() => onStart(work.id)}>
        <WorkIcon work={work} /><span>{work.name}</span>
        {runs.schedules.some((row) => row.work === work.id && row.news?.kind === "done")
          && <i className="work-dot" role="img" aria-label={tr("web.work.news_done")} title={tr("web.work.news_done")} />}
      </button>
      {onEdit && <button type="button" className="icon-button work-edit" onClick={() => onEdit(work.id)}
        aria-label={tr("web.work.edit_named", { name: work.name })} data-tip={tr("web.work.edit")}>
        <SlidersHorizontal size={13} /></button>}
    </div>
    <RunRow work={work.id} onScreen={runs.onScreen} />
    <WorkNews work={work} runs={runs} onStart={() => onStart(work.id)} /></Fragment>)}
    {works.length > SHOWN && <button type="button" className="work-more" aria-expanded={all} onClick={() => setAll(!all)}>
      <CaretRight size={12} aria-hidden="true" />
      {all ? tr("web.work.fewer") : tr("web.work.more_works", { count: works.length - listed.length })}
    </button>}
  </section>;
}

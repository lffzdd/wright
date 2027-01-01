import { useEffect, useRef } from "react";
import { useT } from "../../i18n";
import { MarkdownContent } from "../code/Markdown";
import { shortTime } from "../inspector/Inspector";
import { stamp } from "./shared";
import { Tag } from "../ui/Tag";

export type ScheduleRun = Record<string, unknown>;

const GOING = new Set(["running", "dispatched", "queued", "waiting_retry"]);
export const isGoing = (run: ScheduleRun) => GOING.has(String(run.status));

function runTone(status: string): "ok" | "danger" | "accent" | "neutral" {
  if (status === "completed") return "ok";
  if (status === "failed") return "danger";
  return GOING.has(status) ? "accent" : "neutral";
}

/** What became of a schedule: each run with its answer. */
export function RunList({ runs, onOpen }: { runs: ScheduleRun[]; onOpen: (id: string) => void }) {
  const tr = useT();
  const list = useRef<HTMLUListElement>(null);
  // Opened from a menu, it may be below what is on screen.
  useEffect(() => { list.current?.scrollIntoView?.({ block: "nearest" }); }, []);
  return <ul ref={list} className="run-list" aria-label={tr("web.panel.history")}>
    {runs.length ? runs.map((run) => <RunRow key={String(run.id ?? run.run_id)} run={run} onOpen={onOpen} />)
      : <li className="empty-small">{tr("web.panel.no_runs")}</li>}
  </ul>;
}

function RunRow({ run, onOpen }: { run: ScheduleRun; onOpen: (id: string) => void }) {
  const tr = useT();
  const status = String(run.status ?? "");
  const at = stamp(run.started_at) ?? stamp(run.created_at);
  const result = String(run.result || "");
  const error = String(run.error || "");
  return <li>
    {run.question ? <Tag tone="warning" tip={String(run.question)}>{tr("web.work.news_asks")}</Tag>
      : <Tag tone={runTone(status)}>{tr(`web.panel.run_status.${status}`)}</Tag>}
    {at && <span className="cap-row-time">{shortTime(at)}</span>}
    {Boolean(run.openable) && <button type="button" className="button run-open" onClick={() => onOpen(String(run.id))}>
      {tr("web.panel.open_run")}</button>}
    {result && <div className="run-outcome"><MarkdownContent content={result} /></div>}
    {!result && error && <p className="run-outcome">{error}</p>}
  </li>;
}

import { useState } from "react";
import { api } from "../../../api";
import { getLocale, present, useT } from "../../../i18n";
import type { HookRun, HooksView } from "../../../types";
import { formatDuration } from "../../cards/values";
import { Icon } from "../../ui/Icon";
import { Tag } from "../capability";
import { relativeTime } from "../memory/labels";
import { ProjectHooks } from "./ProjectHooks";
import { messageOf, type HooksState } from "./resources";

const RUNS_SHOWN = 5;
const CHECKED_MS = 1600;
const RESULT_TONE = {
  allowed: "neutral", changed: "accent", denied: "warning", failed: "danger", failed_blocked: "danger",
} as const satisfies Record<HookRun["result"], string>;

type Tr = ReturnType<typeof useT>;

/** Which hooks open sessions use, when that is not simply "the ones in this file". */
function outdatedText(tr: Tr, view: HooksView): string {
  const count = view.outdated_sessions;
  if (!count || view.error) return "";
  if (!view.path) return tr("web.hooks.outdated_cleared", { count });
  return tr(count === 1 ? "web.hooks.outdated_one" : "web.hooks.outdated", { count });
}

function HookRuns({ runs }: { runs: HookRun[] }) {
  const tr = useT();
  const [all, setAll] = useState(false);
  if (!runs.length) return <p className="hint hooks-note">{tr("web.hooks.runs_none")}</p>;
  return <div className="hook-runs">
    <h4>{tr("web.hooks.runs")}</h4>
    <ul>
      {(all ? runs : runs.slice(0, RUNS_SHOWN)).map((run) => {
        const when = new Date(run.time * 1000);
        return <li key={run.id}>
          <span className="settings-label row-t">{run.hook}</span>
          <Tag>{run.event}</Tag>
          <Tag tone={RESULT_TONE[run.result]}>{tr(`web.hooks.result.${run.result}`)}</Tag>
          <span className="hook-run-when" title={when.toLocaleString(getLocale())}>
            {run.duration_ms !== null && <>{formatDuration(run.duration_ms)} · </>}
            {relativeTime(tr, when.toISOString())}
          </span>
          {run.detail && <p className="hint">{run.detail}</p>}
        </li>;
      })}
    </ul>
    {!all && runs.length > RUNS_SHOWN && <button type="button" className="text-button" onClick={() => setAll(true)}>
      {tr("web.hooks.runs_all", { count: runs.length })}</button>}
  </div>;
}

/** The hooks file as it is on disk: its hooks, whether it is valid, and what hooks did lately. Never edits it. */
export function HooksCard({ hooks }: { hooks: HooksState }) {
  const tr = useT();
  const [checking, setChecking] = useState(false);
  const [checked, setChecked] = useState(false);
  const [openError, setOpenError] = useState("");
  const view = hooks.data;
  const runs = hooks.runs.data?.runs;
  const problem = hooks.error || hooks.runs.error || openError;
  const problemLine = problem && <p className="settings-problem hooks-note" role="alert">{problem}</p>;
  if (!view) return problemLine || null;

  const check = async () => {
    setChecking(true); setOpenError("");
    const failure = await hooks.refetch();
    void hooks.runs.refetch();
    void hooks.project.refetch();
    setChecking(false);
    if (failure) return;
    setChecked(true);
    window.setTimeout(() => setChecked(false), CHECKED_MS);
  };
  const open = () => {
    setOpenError("");
    api.openHooksFile().catch((reason: unknown) => setOpenError(messageOf(reason)));
  };
  const outdated = outdatedText(tr, view);
  const count = view.hooks.length;
  let title = tr(count === 1 ? "web.hooks.count_one" : "web.hooks.count", { count });
  if (!count) title = tr("web.hooks.empty");
  if (view.error) title = tr("web.hooks.invalid");

  return <>
    {!view.path && <p className="hint hooks-note">{tr("web.hooks.none")}</p>}
    {!view.path && outdated && <p className="hint hooks-note">{outdated}</p>}
    {view.path && <div className="settings-row srow hooks-file">
      <div className="row-txt">
        <span className="settings-label row-t">{title}</span>
        {view.from_option && <p className="hint">{tr("web.hooks.from_option")}</p>}
        {!view.code && <p className="hint"><code className="path-chip" title={view.path}>{view.path}</code></p>}
        {view.error && <p className="settings-problem" role="alert">{present(view.code, view.params, view.error)}</p>}
        <p className="hint">{outdated || tr(view.error ? "web.hooks.blocked" : "web.hooks.effect")}</p>
      </div>
      <div className="row-ctl settings-file-actions">
        <button type="button" className="icon-button" aria-label={tr("web.hooks.open")} title={tr("web.hooks.open")}
          onClick={open}><Icon name="external" size={15} /></button>
        <button type="button" className="button sbtn" disabled={checking} aria-busy={checking}
          onClick={() => { void check(); }}>
          <Icon name={checked ? "check" : "retry"} size={13} />{tr(checked ? "web.hooks.checked" : "web.hooks.reload")}
        </button>
      </div>
    </div>}
    {problemLine}
    {count > 0 && <ul className="hook-list">
      {view.hooks.map((hook, index) => <li key={`${hook.event}-${index}`}>
        <Tag>{hook.event}</Tag>
        <span className="settings-label row-t">{hook.name}</span>
        {hook.matcher !== "*" && <span className="hint">{tr("web.hooks.matcher", { matcher: hook.matcher })}</span>}
        <code>{hook.command.join(" ")}</code>
      </li>)}
    </ul>}
    <ProjectHooks hooks={hooks} />
    {runs && (view.path || runs.length > 0) && <HookRuns runs={runs} />}
  </>;
}

import { present, useT } from "../../../i18n";
import { Tag } from "../capability";
import type { HooksState } from "./resources";

const TONE = { approved: "accent", rejected: "neutral", unasked: "warning" } as const;

/** The hooks this repository brings along, and whether they may run. */
export function ProjectHooks({ hooks }: { hooks: HooksState }) {
  const tr = useT();
  const { data: view, error } = hooks.project;
  if (error) return <p className="settings-problem hooks-note" role="alert">{error}</p>;
  if (!view || (view.status === "none" && !view.problems.length)) return null;
  return <div className="project-hooks">
    {view.status !== "none" && <div className="settings-row srow hooks-file">
      <div className="row-txt">
        <span className="settings-label row-t">{tr("web.hooks.project")}</span>
        <Tag tone={TONE[view.status]}>{tr(`web.hooks.project.${view.status}`)}</Tag>
        <p className="hint">{tr("web.hooks.project.hint", { files: view.files.join(", ") })}</p>
      </div>
      <div className="row-ctl">
        {view.status !== "rejected" && <button type="button" className="button sbtn"
          onClick={() => { void hooks.approveProject(false); }}>{tr("web.hooks.refuse")}</button>}
        {view.status !== "approved" && <button type="button" className="button sbtn"
          onClick={() => { void hooks.approveProject(true); }}>{tr("web.hooks.approve")}</button>}
      </div>
    </div>}
    {view.problems.map((problem) => <p className="settings-problem hooks-note" key={`${problem.file}-${problem.text}`}>
      {problem.file}: {present(problem.code, problem.params, problem.text)}</p>)}
    {view.hooks.length > 0 && <ul className="hook-list">
      {view.hooks.map((hook, index) => <li key={`${hook.event}-${index}`}>
        <Tag>{hook.event}</Tag>
        {!["", "*"].includes(hook.matcher) && <span className="hint">
          {tr("web.hooks.matcher", { matcher: hook.matcher })}</span>}
        <code>{hook.command}</code>
      </li>)}
    </ul>}
  </div>;
}

import { useContext, useEffect, useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { KnowledgeScopeView, KnowledgeStatusView, KnowledgeWhere } from "../../types";
import { WorkBricksContext } from "./workBricks";

const SCOPES: KnowledgeWhere[] = ["project", "everywhere"];

/** Which documents a work looks in. None picked is all of them, also those added later. */
export function WorkSources() {
  const tr = useT();
  const sources = useContext(WorkBricksContext)?.sources;
  const projectId = sources?.projectId ?? null;
  const [status, setStatus] = useState<KnowledgeStatusView | null>(null);
  useEffect(() => {
    let current = true;
    api.knowledgeStatus(projectId).then((next) => { if (current) setStatus(next); }, () => undefined);
    return () => { current = false; };
  }, [projectId]);
  if (!sources || !status) return null;

  const { chosen, choose } = sources;
  const there = SCOPES.flatMap((scope) => (status[scope]?.sources ?? []).map(({ id }) => `${scope}:${id}`));
  const elsewhere = chosen.filter((id) => !there.includes(id)).length;
  const toggle = (id: string, on: boolean) => choose(on ? [...chosen, id] : chosen.filter((item) => item !== id));
  return <section className="work-sources">
    <h3>{tr("web.work.sources")}</h3>
    {there.length > 0 || elsewhere > 0 ? <label>
      <input type="checkbox" checked={!chosen.length} disabled={!chosen.length} onChange={() => choose([])} />
      <span>{tr("web.work.sources_all")}</span>
    </label> : <p className="hint">{tr("web.work.sources_none")}</p>}
    {SCOPES.map((scope) => <Scope key={scope} scope={scope} view={status[scope]} chosen={chosen} onToggle={toggle} />)}
    {elsewhere > 0 && <p className="hint">{tr("web.work.sources_elsewhere", { count: elsewhere })}</p>}
  </section>;
}

/** A path is too long for the row; the whole of it shows on hover. */
const lastPart = (path: string) => path.split(/[\\/]/).filter(Boolean).pop() ?? path;

function Scope({ scope, view, chosen, onToggle }: {
  scope: KnowledgeWhere; view: KnowledgeScopeView | null; chosen: string[]; onToggle: (id: string, on: boolean) => void;
}) {
  const tr = useT();
  if (!view?.sources.length) return null;
  return <fieldset>
    <legend>{tr(`web.knowledge.where_${scope}`)}</legend>
    {view.sources.map(({ id, kind, name, path }) => <label key={id} title={path}>
      <input type="checkbox" checked={chosen.includes(`${scope}:${id}`)}
        onChange={(event) => onToggle(`${scope}:${id}`, event.target.checked)} />
      <span>{kind === "path" ? lastPart(name) : name}</span>
    </label>)}
  </fieldset>;
}

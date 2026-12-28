import { useContext, useEffect, useRef } from "react";
import { useT } from "../../i18n";
import type { KnowledgeScopeView, KnowledgeStatusView, KnowledgeWhere } from "../../types";
import { useAddKnowledge } from "../panels/settings/useAddKnowledge";
import { useKnowledge } from "../panels/settings/useKnowledge";
import { WorkBricksContext } from "./workBricks";

const SCOPES: KnowledgeWhere[] = ["project", "everywhere"];

const idsIn = (status: KnowledgeStatusView | null) => status
  && SCOPES.flatMap((scope) => (status[scope]?.sources ?? []).map(({ id }) => `${scope}:${id}`));

type Sources = NonNullable<NonNullable<React.ContextType<typeof WorkBricksContext>>["sources"]>;

/** Which documents a work looks in. None picked is all of them, also those added later. */
export function WorkSources() {
  const sources = useContext(WorkBricksContext)?.sources;
  return sources ? <SourcesOf {...sources} /> : null;
}

function SourcesOf({ chosen, choose, projectId }: Sources) {
  const tr = useT();
  const knowledge = useKnowledge(projectId, "");
  const { status, error, adding } = knowledge;
  const { menu, parts } = useAddKnowledge(knowledge, status?.project ? "project" : "everywhere");
  const there = idsIn(status);
  useTakeUp(there, chosen, choose);
  if (!status || !there) return error ? <p className="settings-problem" role="alert">{error}</p> : null;

  const elsewhere = chosen.filter((id) => !there.includes(id)).length;
  const toggle = (id: string, on: boolean) => choose(on ? [...chosen, id] : chosen.filter((item) => item !== id));
  return <section className="work-sources">
    <header><h3>{tr("web.work.sources")}</h3>{menu}</header>
    {parts}
    {error && <p className="settings-problem" role="alert">{error}</p>}
    {there.length > 0 || elsewhere > 0 ? <label>
      <input type="checkbox" checked={!chosen.length} disabled={!chosen.length} onChange={() => choose([])} />
      <span>{tr("web.work.sources_all")}</span>
    </label> : <p className="hint">{tr("web.work.sources_none")}</p>}
    {SCOPES.map((scope) => <Scope key={scope} scope={scope} view={status[scope]} chosen={chosen} onToggle={toggle} />)}
    {adding && <p className="hint" role="status">{tr("web.knowledge.adding", { name: adding })}</p>}
    {elsewhere > 0 && <p className="hint">{tr("web.work.sources_elsewhere", { count: elsewhere })}</p>}
  </section>;
}

/** What is added here is for this work, so it is chosen too where the work does not look in everything. */
function useTakeUp(there: string[] | null, chosen: string[], choose: (ids: string[]) => void) {
  const known = useRef<string[] | null>(null);
  const joined = there?.join("\n");
  useEffect(() => {
    if (joined === undefined) return;
    const now = joined ? joined.split("\n") : [];
    const added = known.current ? now.filter((id) => !known.current?.includes(id) && !chosen.includes(id)) : [];
    known.current = now;
    if (added.length && chosen.length) choose([...chosen, ...added]);
  }, [joined, chosen, choose]);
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

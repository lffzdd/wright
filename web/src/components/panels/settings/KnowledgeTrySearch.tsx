import { useState, type FormEvent } from "react";
import { useT } from "../../../i18n";
import type { KnowledgeHitView } from "../../../types";
import { HelpTip } from "../../ui/Drawer";
import { Icon } from "../../ui/Icon";
import { isImeComposing } from "../../ui/keyboard";
import { Tag } from "../capability";
import { splitMatches } from "./knowledgeMatches";
import { useTrySearch } from "./useTrySearch";

/** A search as the agent would do it, with where each passage is and how it was found. */
export function KnowledgeTrySearch({ projectId }: { projectId: string | null }) {
  const tr = useT();
  const [query, setQuery] = useState("");
  const { searching, found, error, search } = useTrySearch(projectId);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void search(query.trim());
  };
  return <section className="knowledge-try">
    <div className="knowledge-head"><h3>{tr("web.knowledge.try")}</h3><HelpTip text={tr("web.knowledge.try_hint")} /></div>
    <form onSubmit={submit}>
      <input value={query} placeholder={tr("web.knowledge.try_placeholder")} aria-label={tr("web.knowledge.try")}
        onChange={(event) => setQuery(event.target.value)}
        onKeyDown={(event) => { if (isImeComposing(event) && event.key === "Enter") event.preventDefault(); }} />
      <button type="submit" className="button" disabled={searching || !query.trim()}>
        <Icon name="search" size={14} />{tr(searching ? "web.knowledge.searching" : "web.knowledge.search")}
      </button>
    </form>
    {error && <p className="settings-problem" role="alert">{error}</p>}
    {found?.note && <p className="hint">{found.note}</p>}
    {found && <div role="status">{!found.hits.length && <p className="hint">{tr("web.knowledge.no_hits")}</p>}</div>}
    {found?.reranked && found.hits.length > 0 && <p className="hint">{tr("web.knowledge.reranked")}</p>}
    {found && found.hits.length > 0 && <ol className="knowledge-hits">
      {found.hits.map((hit) => <Hit key={`${hit.source} ${hit.chunk_index}`} hit={hit} query={found.query} />)}
    </ol>}
  </section>;
}

function Hit({ hit, query }: { hit: KnowledgeHitView; query: string }) {
  const tr = useT();
  const source = hit.source.replace(/^upload:/, "");
  const page = hit.page ? tr("web.knowledge.page", { page: hit.page }) : "";
  const line = hit.line ? tr("web.knowledge.line", { line: hit.line }) : "";
  const text = hit.content.replace(/^\[page \d+\]\n/gm, "").replace(/\n{2,}/g, "\n").trim();
  return <li>
    <div className="knowledge-hit-head">
      <b title={source}>{[source, page, line].filter(Boolean).join(" · ")}</b>
      {hit.methods.map((method) => <Tag key={method} tone={method === "vector" ? "accent" : "neutral"}>
        {tr(`web.knowledge.found_${method}`)}
      </Tag>)}
    </div>
    <p>{splitMatches(text, query).map(({ text: part, match }, index) => {
      return match ? <mark key={index}>{part}</mark> : part;
    })}</p>
  </li>;
}

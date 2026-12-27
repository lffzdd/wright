import { useState } from "react";
import { useT } from "../../../i18n";
import type { KnowledgeFile, KnowledgeSearchView } from "../../../types";
import { Icon } from "../../ui/Icon";
import { isImeComposing } from "../../ui/keyboard";
import { Select } from "../../ui/Select";

/** Every file under knowledge.paths: indexed with its passage count, or skipped with why. */
export function KnowledgeFiles({ files }: { files: KnowledgeFile[] }) {
  const tr = useT();
  if (!files.length) return null;
  const skipped = files.filter((file) => file.status === "skipped").length;
  const indexed = files.length - skipped;
  return <details className="kfiles">
    <summary>{tr(indexed === 1 ? "web.knowledge.files_one" : "web.knowledge.files", { count: indexed, skipped })}</summary>
    <ul className="kfiles-list">
      {files.map((file) => <li key={file.path} className={`kfile ${file.status}`}>
        <code title={file.path}>{file.path}</code>
        <span className="kfile-detail">{file.status === "indexed"
          ? tr("web.knowledge.file_chunks", { count: file.chunks })
          : tr(`web.knowledge.skip.${file.reason}`)}</span>
      </li>)}
    </ul>
  </details>;
}

/** BM25 scores in a tiny index can be very small; keep them readable instead of 0.0000. */
function formatScore(score: number): string {
  return Math.abs(score) >= 0.001 || score === 0 ? score.toFixed(4) : score.toExponential(1);
}

/** Search the index from the page, with the scores and lines the tool would see. */
export function KnowledgeTrySearch({ result, searching, onSearch }: {
  result: KnowledgeSearchView | null;
  searching: boolean;
  onSearch: (query: string) => void;
}) {
  const tr = useT();
  const [query, setQuery] = useState("");
  return <div className="ksearch">
    <form className="ksearch-form" onSubmit={(event) => { event.preventDefault(); onSearch(query); }}>
      <input className="input" value={query} placeholder={tr("web.knowledge.try_placeholder")}
        aria-label={tr("web.knowledge.try_label")} onChange={(event) => setQuery(event.target.value)}
        onKeyDown={(event) => { if (isImeComposing(event) && event.key === "Enter") event.preventDefault(); }} />
      <button type="submit" className="button" disabled={searching || !query.trim()}>
        <Icon name="search" size={13} />{tr(searching ? "web.knowledge.searching" : "web.knowledge.try")}
      </button>
    </form>
    {result && <div className="ksearch-result" role="status">
      <p className="hint">
        {tr(`web.knowledge.mode.${result.mode}`)}{result.reranked ? ` ${tr("web.knowledge.mode.reranked")}` : ""}
        {result.note ? ` ${result.note}` : ""}
      </p>
      {!result.hits.length && <p className="hint">{tr("web.knowledge.no_hits")}</p>}
      <ol className="ksearch-hits">
        {result.hits.map((hit) => <li key={`${hit.source}:${hit.chunk_index}`}>
          <div className="ksearch-hit-head">
            <code>{hit.line ? `${hit.source}:${hit.line}` : hit.source}</code>
            <span className="ksearch-score">{formatScore(hit.score)}</span>
          </div>
          <p className="ksearch-snippet">{hit.content}</p>
        </li>)}
      </ol>
    </div>}
  </div>;
}

/**
 * Picks knowledge.embedding_model or knowledge.rerank_model from the models
 * ready providers list; a stored value that is not listed stays selectable.
 */
export function KnowledgeModelPicker({ kind, label, value, models, disabled, apply }: {
  kind: "embedding" | "rerank";
  label: string;
  value: string;
  models: string[];
  disabled: boolean;
  apply: (value: unknown) => void;
}) {
  const tr = useT();
  const listed = value && !models.includes(value) ? [value, ...models] : models;
  const options = [
    { value: "", label: tr(`web.knowledge.${kind}_off`) },
    ...listed.map((ref) => ({ value: ref, label: ref })),
  ];
  return <Select className="field-select" ariaLabel={label} value={value} disabled={disabled} options={options}
    align="end" matchWidth placeholder={models.length ? undefined : tr(`web.knowledge.${kind}_none_listed`)}
    onChange={(next) => apply(next || null)} />;
}

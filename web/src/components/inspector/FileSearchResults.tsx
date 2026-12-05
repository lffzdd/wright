import { TreeStructure } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import { FileIcon, highlightName } from "./fileIcons";
import { absolutePath, splitPath } from "./filesModel";

export type SearchResults = { query: string; paths: string[] } | { query: string; error: string };

function ResultList({ results, paths, query, canRead, projectRoot, openFile, reveal }: {
  results: SearchResults;
  paths: string[];
  query: string;
  canRead: boolean;
  projectRoot?: string;
  openFile: (path: string) => void;
  reveal: (path: string, isDir: boolean) => void;
}) {
  const tr = useT();
  if (results.query !== query.trim()) return <p className="hint files-delayed" role="status">{tr("web.inspector_loading")}</p>;
  if ("error" in results) return <p className="form-error" role="alert">{results.error}</p>;
  if (!paths.length) return <p className="empty-small">{tr("web.files.no_match")}</p>;
  return <div className="tree files-list files-results-list" key={results.query}>{paths.map((path) => {
    const { dir, name } = splitPath(path);
    return <div key={path} className="files-result">
      <button type="button" className="tree-row files-row" data-path={path} disabled={!canRead}
        title={absolutePath(path, projectRoot)} onClick={() => openFile(path)}>
        <span className="tree-slot" aria-hidden="true" />
        <FileIcon name={name} />
        <span className="name">{highlightName(name, query)}</span>
        {dir && <span className="tree-path">{dir}</span>}
      </button>
      <span className="files-row-actions"><button type="button" className="icon-button files-locate"
        onClick={() => reveal(path, false)} aria-label={tr("web.files.locate")}
        title={`${tr("web.files.locate")}: ${path}`}><TreeStructure size={13} /></button></span>
    </div>;
  })}</div>;
}

/** Files whose path matches the filter; each opens, or shows its place in the tree. */
export function FileSearchResults(props: Omit<Parameters<typeof ResultList>[0], "results"> & {
  results: SearchResults | null;
}) {
  const tr = useT();
  const { results } = props;
  return <section className="files-section files-results" aria-label={tr("web.files.results")}>
    {results
      ? <ResultList {...props} results={results} />
      : <p className="hint files-delayed" role="status">{tr("web.inspector_loading")}</p>}
  </section>;
}

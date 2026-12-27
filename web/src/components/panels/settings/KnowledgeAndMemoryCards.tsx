import { useEffect, useState } from "react";
import { api } from "../../../api";
import { useCopyFeedback } from "../../../app/useCopyFeedback";
import { useT } from "../../../i18n";
import type { KnowledgeStatusView, MemorySummaryView } from "../../../types";
import { Icon } from "../../ui/Icon";
import { shortPath } from "./AdvancedDetails";
import { KnowledgeFiles, KnowledgeTrySearch } from "./KnowledgeIndexTools";
import { useKnowledgeIndex } from "./useKnowledgeIndex";

function KnowledgeCheckItem({
  ok,
  label,
  detail,
  title,
}: {
  ok: boolean;
  label: string;
  detail: string;
  title?: string;
}) {
  return <li className={`kstatus-item${ok ? " ok" : " miss"}`} title={title}>
    <span className="kstatus-mark" aria-hidden="true">
      {ok ? <Icon name="check" size={12} strokeWidth={2.4} /> : <span className="prov-dot warning" />}
    </span>
    <span className="kstatus-label">{label}</span>
    <span className="kstatus-detail">{detail}</span>
  </li>;
}

const SOURCE_DETAIL: Record<string, string> = {
  "": "web.knowledge.source.found",
  missing: "web.knowledge.source.missing",
  outside_project: "web.knowledge.source.outside",
};

/** How searches run now: keyword, hybrid, or hybrid still waiting for its vectors. */
function searchMode(status: KnowledgeStatusView): string {
  if (status.search === "keyword") return "web.knowledge.status.keyword";
  return status.embedding?.indexed ? "web.knowledge.status.hybrid" : "web.knowledge.status.hybrid_pending";
}

/**
 * What knowledge_search indexes: each knowledge.paths entry, what the index
 * holds, every file's state, a rebuild, and a trial search.
 */
export function KnowledgeStatusCard({ projectId, refreshKey }: { projectId: string | null; refreshKey: string }) {
  const tr = useT();
  const index = useKnowledgeIndex(projectId, refreshKey);
  const { status } = index;
  if (!status) return null;
  const { documents, chunks } = status.index;
  const summary = status.index.exists && documents > 0
    ? tr("web.knowledge.status.indexed", { documents, chunks })
    : tr("web.knowledge.status.first_search");
  const problem = status.embedding?.problem;
  const rerankProblem = status.rerank?.problem;
  return <div className={`kstatus-card ${status.ready ? "ready" : "incomplete"}`} role="status">
    <div className="kstatus-head">
      <span className={`prov-dot ${status.ready ? "ok" : "warning"}`} aria-hidden="true" />
      <span className="kstatus-head-text">
        {tr(status.ready ? "web.knowledge.status.ready" : "web.knowledge.status.no_source")}
      </span>
      {status.ready && <button type="button" className="text-button kstatus-rebuild" disabled={index.rebuilding}
        onClick={() => void index.rebuild()}>
        <Icon name="retry" size={12} />{tr(index.rebuilding ? "web.knowledge.rebuilding" : "web.knowledge.rebuild")}
      </button>}
    </div>
    {status.ready && <p className="hint">{summary} {tr(searchMode(status))}</p>}
    {problem && <p className="kstatus-problem">{tr("web.knowledge.embedding_problem", { problem })}</p>}
    {rerankProblem && <p className="kstatus-problem">{tr("web.knowledge.rerank_problem", { problem: rerankProblem })}</p>}
    <ul className="kstatus-list">
      {status.sources.map((source) => <KnowledgeCheckItem key={source.entry} ok={source.ok} label={source.entry}
        detail={tr(SOURCE_DETAIL[source.reason] ?? "web.knowledge.source.missing")} title={source.path} />)}
    </ul>
    <KnowledgeFiles files={status.files ?? []} />
    {status.ready && <KnowledgeTrySearch result={index.result} searching={index.searching}
      onSearch={(query) => void index.search(query)} />}
    {index.error && <p className="form-error" role="alert">{index.error}</p>}
  </div>;
}

/** Compact overview of stored memories with one-click navigation to MemoryPage. */
export function MemorySummaryCard({
  projectId,
  home,
  projectRoot,
  onOpenMemory,
}: {
  projectId: string | null;
  home?: string;
  projectRoot?: string | null;
  onOpenMemory?: () => void;
}) {
  const tr = useT();
  const [summary, setSummary] = useState<MemorySummaryView | null>(null);
  const { copied, copy } = useCopyFeedback(1600);

  useEffect(() => {
    let alive = true;
    api.memorySummary(projectId).then((value) => {
      if (alive) setSummary(value);
    }).catch(() => {
      if (alive) setSummary(null);
    });
    return () => { alive = false; };
  }, [projectId]);

  if (!summary && !onOpenMemory) return null;
  const copyDir = () => {
    if (!summary?.storage_dir) return;
    void copy(summary.storage_dir);
  };
  return <div className="mem-summary-card">
    <div className="mem-summary-main">
      <div className="mem-summary-stats">
        {summary ? tr("web.memory.settings_counts", {
          facts: summary.facts,
          episodes: summary.episodes,
          commitments: summary.commitments,
        }) : tr("web.memory")}
      </div>
      {summary?.storage_dir && <div className="mem-summary-path">
        <code title={summary.storage_dir}>{shortPath(summary.storage_dir, home, projectRoot)}</code>
        <button type="button" className="icon-button sm"
          aria-label={tr("web.settings.copy_path")} title={tr(copied ? "web.copied" : "web.settings.copy_path")}
          onClick={copyDir}>
          <Icon name={copied ? "check" : "copy"} size={12} />
        </button>
      </div>}
    </div>
    {onOpenMemory && <button type="button" className="button sbtn" onClick={onOpenMemory}>
      {tr("web.memory.manage_open")}<Icon name="chevron" size={12} />
    </button>}
  </div>;
}

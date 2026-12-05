import { useCallback, useEffect, useState } from "react";
import { api } from "../../../api";
import { copyText } from "../../../app/browser";
import { useT } from "../../../i18n";
import type { KnowledgeStatusView, MemorySummaryView } from "../../../types";
import { Icon } from "../../ui/Icon";

function KnowledgeCheckItem({
  ok,
  label,
  detail,
  title,
  action,
}: {
  ok: boolean;
  label: string;
  detail: string;
  title?: string;
  action?: { label: string; busy: boolean; onClick: () => void };
}) {
  return <li className={`kstatus-item${ok ? " ok" : " miss"}`} title={title}>
    <span className="kstatus-mark" aria-hidden="true">
      {ok ? <Icon name="check" size={12} strokeWidth={2.4} /> : <span className="prov-dot warning" />}
    </span>
    <span className="kstatus-label">{label}</span>
    <span className="kstatus-detail">{detail}</span>
    {action && <button type="button" className="button sbtn kstatus-btn"
      disabled={action.busy} onClick={action.onClick}>{action.label}</button>}
  </li>;
}

/** Read-only readiness check for knowledge_search paths and SiliconFlow provider/key. */
export function KnowledgeStatusCard({
  projectId,
  refreshKey,
  onEnableProvider,
}: {
  projectId: string | null;
  refreshKey: string;
  onEnableProvider: (mode: "add" | "enable") => Promise<void>;
}) {
  const tr = useT();
  const [status, setStatus] = useState<KnowledgeStatusView | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    let alive = true;
    api.knowledgeStatus(projectId).then((value) => {
      if (alive) { setStatus(value); setError(""); }
    }).catch(() => {
      if (alive) setStatus(null);
    });
    return () => { alive = false; };
  }, [projectId]);

  useEffect(() => load(), [load, refreshKey]);
  if (!status) return null;

  const enableProvider = async (mode: "add" | "enable") => {
    setBusy(true);
    setError("");
    try {
      await onEnableProvider(mode);
      setStatus(await api.knowledgeStatus(projectId));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  };

  if (status.ready) {
    return <div className="kstatus-card ready" role="status">
      <span className="prov-dot ok" aria-hidden="true" />
      <span className="kstatus-head-text">{tr("web.knowledge.status.ready")}</span>
      {status.index.path && <code className="kstatus-path" title={status.index.path}>{status.index.path}</code>}
    </div>;
  }

  let keyDetail = tr("web.knowledge.status.ok");
  let keyAction: { label: string; busy: boolean; onClick: () => void } | undefined;
  if (!status.api_key.ok) {
    if (status.api_key.status === "provider_missing") {
      keyDetail = tr("web.knowledge.status.provider_missing");
      keyAction = {
        label: tr("web.knowledge.status.add_provider"),
        busy,
        onClick: () => void enableProvider("add"),
      };
    } else if (status.api_key.status === "provider_disabled") {
      keyDetail = tr("web.knowledge.status.provider_disabled");
      keyAction = {
        label: tr("web.knowledge.status.enable_provider"),
        busy,
        onClick: () => void enableProvider("enable"),
      };
    } else {
      keyDetail = tr("web.knowledge.status.key_missing");
    }
  }

  let ragDetailKey = "web.runtime.empty";
  if (status.rag_dir.ok) ragDetailKey = "web.knowledge.status.ok";
  else if (status.rag_dir.configured) ragDetailKey = "web.knowledge.status.rag_missing";
  let indexDetailKey = "web.runtime.empty";
  if (status.index.ok) indexDetailKey = "web.knowledge.status.ok";
  else if (status.index.path) indexDetailKey = "web.knowledge.status.file_missing";

  return <div className="kstatus-card incomplete" role="status">
    <div className="kstatus-head">
      <span className="prov-dot warning" aria-hidden="true" />
      <span className="kstatus-head-text">{tr("web.knowledge.status.incomplete")}</span>
    </div>
    <ul className="kstatus-list">
      <KnowledgeCheckItem
        ok={status.rag_dir.ok}
        label={tr("web.setting.knowledge.rag_dir")}
        detail={tr(ragDetailKey)}
        title={status.rag_dir.path || undefined}
      />
      <KnowledgeCheckItem
        ok={status.index.ok}
        label={tr("web.setting.knowledge.index")}
        detail={tr(indexDetailKey)}
        title={status.index.path || undefined}
      />
      <KnowledgeCheckItem
        ok={status.api_key.ok}
        label={tr("web.knowledge.key_title")}
        detail={keyDetail}
        title={status.api_key.reason || undefined}
        action={keyAction}
      />
    </ul>
    {error && <p className="settings-problem" role="alert">{error}</p>}
  </div>;
}

/** Compact overview of stored memories with one-click navigation to MemoryPage. */
export function MemorySummaryCard({
  projectId,
  onOpenMemory,
}: {
  projectId: string | null;
  onOpenMemory?: () => void;
}) {
  const tr = useT();
  const [summary, setSummary] = useState<MemorySummaryView | null>(null);
  const [copied, setCopied] = useState(false);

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
    void copyText(summary.storage_dir).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    }).catch(() => undefined);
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
        <code title={summary.storage_dir}>{summary.storage_dir}</code>
        <button type="button" className="icon-button icon-btn sm"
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

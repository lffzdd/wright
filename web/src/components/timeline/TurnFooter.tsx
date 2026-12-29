import { Sparkle } from "@phosphor-icons/react";
import { useState, type ReactNode } from "react";
import { ReplyActions } from "../cards/Messages";
import { useOpenFile } from "../code/openFile";
import { CacheRate } from "../ui/CacheRate";
import { Icon } from "../ui/Icon";
import { useT } from "../../i18n";
import { formatElapsed, formatTokens } from "../../numbers";
import { TurnPictures } from "./TurnPictures";
import type { TurnFileChange, TurnSummary } from "./turnSummary";

/**
 * Original Loom end of turn: optional .sum file card, then
 * 完成 · duration · tokens. Rounds (when > 1) and cost sit quieter on the
 * same row. Copy/fork/regenerate appear on hover.
 */
export function TurnFooter({
  summary, latest, enter, reply, onViewChanges, onSuggest, onRegenerate, onFork, onViewRequests, onToMain, onKeep,
}: {
  summary: TurnSummary;
  latest?: boolean;
  enter?: boolean;
  reply?: string;
  onViewChanges?: () => void;
  onSuggest?: (text: string) => void;
  onRegenerate?: () => void;
  onFork?: () => void;
  onToMain?: () => void;
  onKeep?: () => void;
  /** Opens what was sent to the model in this turn. */
  onViewRequests?: () => void;
}) {
  const tr = useT();
  const suggestions = summary.ended === "interrupted" && latest ? [tr("web.turn.continue")] : summary.suggestions;
  const hasUsage = summary.inputTokens != null || summary.outputTokens != null;
  const hasFoot = summary.ended !== "failed" || hasUsage || reply !== undefined;
  return <div className={`turn-footer-block${latest ? " latest" : ""}${enter ? " enter" : ""}`}>
    {summary.fileChanges && <FileSummary files={summary.fileChanges} count={summary.files}
      additions={summary.additions} deletions={summary.deletions} reply={reply} onViewChanges={onViewChanges} />}
    {Boolean(suggestions?.length) && onSuggest && <div className="followups">
      {suggestions!.slice(0, 4).map((text) => <button type="button" key={text} className="fu" onClick={() => onSuggest(text)}>
        <Sparkle className="ic" size={13} aria-hidden="true" />{text}
      </button>)}
    </div>}
    {hasFoot && <div className="turn-foot">
      <TurnResult summary={summary} />
      {reply !== undefined && <span className="tf-actions">
        <ReplyActions text={reply} onFork={onFork} onRegenerate={onRegenerate} onViewRequests={onViewRequests}
          onToMain={onToMain} onKeep={onKeep} />
      </span>}
    </div>}
  </div>;
}

/** With more files than this the list starts folded, so it does not push the answer away. */
const FILES_SHOWN = 6;

function FileSummary({ files, count, additions, deletions, reply, onViewChanges }: {
  files: TurnFileChange[]; count: number; additions: number; deletions: number; reply?: string;
  onViewChanges?: () => void;
}) {
  const tr = useT();
  const openFile = useOpenFile();
  const [all, setAll] = useState(false);
  if (files.length === 1 && count === 1) {
    const [only] = files;
    return <div className="sum sum-one">
      <div className="sum-head sum-single">
        <button type="button" className={`sum-single-file${only.deleted ? " deleted" : ""}`} disabled={only.deleted}
          onClick={() => openFile?.(only.path)}>
          <Icon name={only.isNew ? "filePlus" : "file"} size={14} />
          <span className="sum-verb">{tr("web.turn.modified_single")}</span>
          <span className="sum-path" title={only.path}>{only.path}</span>
          {only.isNew && <span className="tag-new">{tr("web.file_new")}</span>}
          <FileLines file={only} />
        </button>
        <button type="button" className="text-button sum-view-changes" onClick={onViewChanges} disabled={!onViewChanges}>
          {tr("web.turn.view_changes")}
          <Icon name="chevron" size={13} />
        </button>
      </div>
      <TurnPictures files={files} reply={reply} />
    </div>;
  }
  // Folding away a single row would save nothing.
  const shown = all || files.length <= FILES_SHOWN + 1 ? files : files.slice(0, FILES_SHOWN);
  const titleKey = count === 1 ? "web.turn.modified_files.one" : "web.turn.modified_files";
  return <div className="sum">
    <div className="sum-head">
      <Icon name="diff" size={14} />
      {tr(titleKey, { count })}
      {additions + deletions > 0 && <span className="nums">
        <span className="add-n">+{additions}</span> <span className="del-n">−{deletions}</span>
      </span>}
      <span className="spacer" />
      <button type="button" className="text-button" onClick={onViewChanges} disabled={!onViewChanges}>
        {tr("web.turn.view_changes")}
        <Icon name="chevron" size={13} />
      </button>
    </div>
    {shown.map((file) => <FileRow key={file.path} file={file} />)}
    {shown.length < files.length && <button type="button" className="sum-row sum-more" onClick={() => setAll(true)}>
      {tr("web.turn.more_files", { count: files.length - shown.length })}
    </button>}
    <TurnPictures files={files} reply={reply} />
  </div>;
}

function FileRow({ file }: { file: TurnFileChange }) {
  const tr = useT();
  const openFile = useOpenFile();
  return <button type="button" className={`sum-row${file.deleted ? " deleted" : ""}`} disabled={file.deleted}
    onClick={() => openFile?.(file.path)}>
    <Icon name={file.isNew ? "filePlus" : "file"} size={14} />
    <span>{file.path}</span>{" "}
    {file.isNew && <span className="tag-new">{tr("web.file_new")}</span>}
    <FileLines file={file} />
  </button>;
}

function FileLines({ file }: { file: TurnFileChange }) {
  const tr = useT();
  if (file.deleted) return <span className="fs sum-note">{tr("web.turn.file_deleted")}</span>;
  if (file.binary) return <span className="fs sum-note">{tr("web.turn.file_binary")}</span>;
  return <span className="fs">
    <span className="add-n">+{file.additions}</span> <span className="del-n">−{file.deletions}</span>
  </span>;
}

function TurnResult({ summary }: { summary: TurnSummary }) {
  const tr = useT();
  const tokens = (summary.inputTokens ?? 0) + (summary.outputTokens ?? 0);
  const showTokens = summary.inputTokens != null || summary.outputTokens != null;
  const rounds = summary.modelTurns;
  const cost = summary.costUsd;
  // The card of a failed turn already says that it failed, and why.
  const showOutcome = summary.ended !== "failed";
  const showElapsed = typeof summary.elapsedMs === "number";
  return <>
    {showOutcome && <Outcome ended={summary.ended} />}
    {showElapsed && <>{showOutcome && <span className="sep">·</span>}<span>{formatElapsed(Math.round(summary.elapsedMs! / 1000) * 1000)}</span></>}
    {showTokens && <>
      {(showOutcome || showElapsed) && <span className="sep">·</span>}
      <span>{tr("web.turn.tokens", { count: formatTokens(tokens) })}</span>
    </>}
    {summary.cacheReadTokens ? <Meta>
      <CacheRate cached={summary.cacheReadTokens} input={summary.inputTokens ?? 0} requests={rounds ?? 2} />
    </Meta> : null}
    {rounds != null && rounds > 1 && <Meta>{tr("web.turn.rounds", { count: rounds })}</Meta>}
    {typeof cost === "number" && cost > 0 && <Meta>{tr("web.turn.cost", { amount: fmtCost(cost) })}</Meta>}
  </>;
}

function Meta({ children }: { children: ReactNode }) {
  return <><span className="sep tf-meta">·</span><span className="tf-meta">{children}</span></>;
}

function Outcome({ ended }: { ended: TurnSummary["ended"] }) {
  const tr = useT();
  if (ended === "done") {
    return <><span className="ok"><Icon name="check" size={13} strokeWidth={2.4} /></span><span>{tr("web.turn.done")}</span></>;
  }
  return <><span className="warn"><Icon name="alert" size={13} /></span><span>{tr(`web.turn_${ended}`)}</span></>;
}

function fmtCost(n: number): string {
  return n < 0.01 ? n.toFixed(4) : n.toFixed(2);
}

import { CaretRight } from "@phosphor-icons/react";
import { useT } from "../../../i18n";
import type { KnowledgeSourceView } from "../../../types";
import { Icon, type IconName } from "../../ui/Icon";
import { MenuButton } from "../../ui/Menu";
import { relativeTime } from "../memory/labels";
import { sizeText } from "./knowledgeFiles";

function iconOf(source: KnowledgeSourceView): IconName {
  if (source.kind === "page") return "globe";
  return source.folder ? "folder" : "file";
}

/** What it is: a folder with its count, a page with its age, a file with its size. */
function useDetail(source: KnowledgeSourceView): string {
  const tr = useT();
  if (source.kind === "page") {
    const time = source.fetched ? relativeTime(tr, new Date(source.fetched * 1_000).toISOString()) : "";
    return [source.url?.replace(/^https?:\/\//, ""), time && tr("web.knowledge.fetched", { time })].filter(Boolean).join(" · ");
  }
  if (source.folder) return tr("web.knowledge.folder", { count: source.documents });
  return source.size === null ? "" : sizeText(source.size);
}

/** One source. It says nothing about its state while all is well. */
export function KnowledgeSourceRow({ source, busy, onOpen, onRetry, onRemove }: {
  source: KnowledgeSourceView; busy: boolean; onOpen: () => void; onRetry: () => void; onRemove: () => void;
}) {
  const tr = useT();
  const detail = useDetail(source);
  const problem = source.state === "problem";
  const text = <span className="knowledge-source-text">
    <b title={source.kind === "path" ? source.path : source.name}>{source.name}</b>
    <small title={source.url ?? detail}>{detail}</small>
  </span>;
  return <li className="knowledge-source">
    {source.folder ? <button type="button" className="knowledge-source-main" onClick={onOpen}>
      <Icon name={iconOf(source)} size={16} />{text}
    </button> : <div className="knowledge-source-main"><Icon name={iconOf(source)} size={16} />{text}</div>}
    {source.state !== "ready" && <span className={`knowledge-state ${source.state}`}><i aria-hidden="true" />
      {tr(problem ? `web.knowledge.reason.${source.reason}` : `web.knowledge.state.${source.state}`)}</span>}
    {problem && <button type="button" className="button sbtn" disabled={busy} onClick={onRetry}>{tr("web.knowledge.retry")}</button>}
    <MenuButton label={tr("web.knowledge.more", { name: source.name })} disabled={busy} items={[
      ...source.kind === "page" ? [{ label: tr("web.knowledge.refetch"), icon: <Icon name="retry" size={14} />, onSelect: onRetry }] : [],
      { label: tr("web.knowledge.remove"), icon: <Icon name="trash" size={14} />, danger: true, onSelect: onRemove },
    ]}><Icon name="dots" size={16} /></MenuButton>
    {source.folder && <CaretRight className="knowledge-enter" size={13} aria-hidden="true" />}
  </li>;
}

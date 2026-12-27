import { useT } from "../../../i18n";
import type { KnowledgeSourceView } from "../../../types";
import { Icon, type IconName } from "../../ui/Icon";
import { MenuButton } from "../../ui/Menu";
import { relativeTime } from "../memory/labels";

const MB = 1_000_000;

function sizeText(bytes: number): string {
  return bytes >= MB ? `${(bytes / MB).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1_000))} KB`;
}

function iconOf(source: KnowledgeSourceView): IconName {
  if (source.kind === "page") return "globe";
  return source.folder ? "folder" : "file";
}

/** What it is: a folder with its count, a page with its age, a file with its type and size. */
function useDetail(source: KnowledgeSourceView): string {
  const tr = useT();
  if (source.kind === "page") {
    const time = source.fetched ? relativeTime(tr, new Date(source.fetched * 1_000).toISOString()) : "";
    return [source.url, time && tr("web.knowledge.fetched", { time })].filter(Boolean).join(" · ");
  }
  const type = source.path.split(".").at(-1)?.toUpperCase() ?? "";
  return [
    source.folder ? tr("web.knowledge.folder", { count: source.documents }) : type,
    !source.folder && source.size !== null && sizeText(source.size),
    source.kind === "file" && tr("web.knowledge.copy"),
  ].filter(Boolean).join(" · ");
}

export function KnowledgeSourceRow({ source, busy, onRefetch, onRemove }: {
  source: KnowledgeSourceView; busy: boolean; onRefetch: () => void; onRemove: () => void;
}) {
  const tr = useT();
  const detail = useDetail(source);
  const label = source.state === "problem" ? tr(`web.knowledge.reason.${source.reason}`) : tr(`web.knowledge.state.${source.state}`);
  return <li className="knowledge-source">
    <Icon name={iconOf(source)} size={16} />
    <div className="knowledge-source-text">
      <b title={source.kind === "path" ? source.path : source.name}>{source.name}</b>
      <small title={detail}>{detail}</small>
      {source.skipped_count > 0 && <details>
        <summary>{tr("web.knowledge.left_out", { count: source.skipped_count })}</summary>
        <ul>{source.skipped.map(({ path, reason }) => <li key={path}>
          <code>{path.replace(/^upload:/, "")}</code><span>{tr(`web.knowledge.reason.${reason}`)}</span>
        </li>)}</ul>
      </details>}
    </div>
    <span className={`knowledge-state ${source.state}`}><i aria-hidden="true" />{label}</span>
    <MenuButton label={tr("web.knowledge.more", { name: source.name })} disabled={busy} items={[
      ...source.kind === "page" ? [{ label: tr("web.knowledge.refetch"), icon: <Icon name="retry" size={14} />, onSelect: onRefetch }] : [],
      { label: tr("web.knowledge.remove"), icon: <Icon name="trash" size={14} />, danger: true, onSelect: onRemove },
    ]}><Icon name="dots" size={16} /></MenuButton>
  </li>;
}

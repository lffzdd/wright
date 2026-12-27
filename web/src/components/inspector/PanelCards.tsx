import { CaretRight } from "@phosphor-icons/react";
import { useContext, type CSSProperties, type ReactNode } from "react";
import { useT } from "../../i18n";
import type { GitChange } from "../../types";
import { sentText } from "../session/sentText";
import { SideChatContext } from "../side/sideContext";
import { Icon } from "../ui/Icon";
import { kindLetter, splitPath, sumStats } from "./changeRows";
import { TAB_ICONS, type InspectorTab } from "./panelTabs";

/** The card names this many files; the panel behind it has them all. */
const FILES_NAMED = 6;

export const Stats = ({ add, del }: { add: number; del: number }) => <span className="card-stats">
  <b className="add">+{add}</b> <b className="del">−{del}</b></span>;

/** A card that opens a full panel from its heading; `children` are the rows below. */
function PanelCard({ tab, value, count, rows = 0, extra, onOpen, children }: {
  tab: InspectorTab; value: string; count: number; rows?: number; extra?: ReactNode; onOpen: () => void;
  children?: ReactNode;
}) {
  const tr = useT();
  const label = tr(`web.tab.${tab}`);
  return <section className="activity-card panel-card" aria-label={label} style={{ "--rows": rows } as CSSProperties}>
    <button type="button" className="panel-card-head" data-panel={tab} onClick={onOpen}>
      <Icon name={TAB_ICONS[tab]} size={15} />
      <h3>{label}</h3>
      <small data-count={tab} data-value={count}>{value}</small>
      {extra}
      <CaretRight size={12} weight="bold" aria-hidden="true" />
    </button>
    {children && <div className="activity-list">{children}</div>}
  </section>;
}

/** The files Git has not committed; each opens at its own diff. */
export function ChangesCard({ changes, uncommitted, onOpen, onFile }: {
  changes: GitChange[] | null;
  /** The header's own number; null when unknown. */
  uncommitted: number | null;
  onOpen: () => void;
  onFile: (path: string) => void;
}) {
  const tr = useT();
  // The list can arrive after the number has moved on; the number is the newer one.
  const listed = uncommitted === 0 ? [] : changes ?? [];
  const count = uncommitted ?? listed.length;
  const named = listed.slice(0, FILES_NAMED);
  const stats = sumStats(listed);
  const unknown = uncommitted === null && changes === null;
  const value = tr(count === 1 ? "web.overview.uncommitted_one" : "web.overview.uncommitted", { count });
  return <PanelCard tab="changes" count={count} rows={named.length} onOpen={onOpen}
    value={unknown ? "—" : (count > 0 && value) || tr("web.overview.none")}
    extra={listed.length > 0 && <Stats {...stats} />}>
    {named.length > 0 && <>
      {named.map((row) => {
        const [dir, name] = splitPath(row.path);
        const letter = kindLetter(row.status);
        return <button key={row.path} type="button" className="card-file" title={row.path}
          onClick={() => onFile(row.path)}>
          <span className={`badge ${letter}`}>{letter}</span>
          <span className="card-file-name">{name}<small>{dir}</small></span>
          {!row.binary && <Stats add={row.additions ?? 0} del={row.deletions ?? 0} />}
        </button>;
      })}
      {listed.length > named.length && <button type="button" className="card-file card-more" onClick={onOpen}>
        {tr("web.overview.more_files", { count: listed.length - named.length })}</button>}
    </>}
  </PanelCard>;
}

export function FilesCard({ used, onOpen }: { used: number; onOpen: () => void }) {
  const tr = useT();
  const value = tr(used === 1 ? "web.overview.files_used_one" : "web.overview.files_used", { count: used });
  return <PanelCard tab="files" count={used} onOpen={onOpen} value={used ? value : tr("web.overview.browse")} />;
}

/** The side conversation, once it is open and something was said: its latest question. */
export function AsideCard({ onOpen }: { onOpen: () => void }) {
  const tr = useT();
  const state = useContext(SideChatContext)?.chat.state;
  const asked = state?.timeline?.filter((item) => item.kind === "text" && item.role === "user") ?? [];
  const latest = asked.at(-1);
  if (!latest) return null;
  return <PanelCard tab="aside" count={asked.length} onOpen={onOpen}
    value={state?.active_turn ? tr("web.aside.thinking") : sentText(latest.text ?? "", latest.quotes)} />;
}

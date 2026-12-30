import { Archive, PencilSimple, Trash, XCircle } from "@phosphor-icons/react";
import { useEffect, useRef } from "react";
import { copyText } from "../../app/browser";
import { useT } from "../../i18n";
import type { SessionSummary, Work } from "../../types";
import { BranchIcon, DotsIcon } from "../ui/chromeIcons";
import { Icon } from "../ui/Icon";
import { InlineRename } from "../ui/InlineRename";
import { MenuButton, useContextMenu, type MenuEntry } from "../ui/Menu";
import { WorkIcon } from "../works/WorkIcon";
import { rowTime, sessionTitle } from "./session";
import { branchOf, inWorktree, ownWork, rowState, sessStatus } from "./sessionState";

// Finished sessions carry no mark: only states that need a second look get one.
const STATUS_EXTRAS: Record<string, string> = { running: " status-dot running", error: " fail" };

function StateMark({ state, pending }: { state: string; pending?: boolean }) {
  const status = sessStatus(state, pending);
  const extras = STATUS_EXTRAS[status] ?? "";
  return <span className={`recent-mark sdot st-${status}${extras}`} aria-hidden="true" />;
}

export type RowActions = {
  onRenameStart?: (session: SessionSummary) => void;
  onCopyId?: (session: SessionSummary) => void;
  onArchive?: (session: SessionSummary) => void;
  onDelete?: (session: SessionSummary) => void;
  onClose?: (session: SessionSummary) => void;
};

function sessionMenu(session: SessionSummary, actions: RowActions, tr: ReturnType<typeof useT>): MenuEntry[] {
  const items: MenuEntry[] = [];
  if (actions.onRenameStart) items.push({ label: tr("web.rename"), icon: <PencilSimple size={13} />, onSelect: () => actions.onRenameStart?.(session) });
  items.push({
    label: tr("web.copy_session_id"),
    icon: <Icon name="copy" size={13} />,
    onSelect: () => {
      copyText(session.session_id).then(() => actions.onCopyId?.(session)).catch(() => undefined);
    },
  });
  if (actions.onArchive || actions.onClose || actions.onDelete) items.push("separator");
  if (actions.onClose) {
    items.push({ label: tr("web.close_session"), icon: <XCircle size={13} />, onSelect: () => actions.onClose?.(session) });
  }
  if (actions.onArchive) items.push({ label: tr("web.archive"), icon: <Archive size={13} />, onSelect: () => actions.onArchive?.(session) });
  if (actions.onDelete) {
    items.push({ label: tr("web.delete_session"), icon: <Trash size={13} />, danger: true, onSelect: () => actions.onDelete?.(session) });
  }
  return items;
}

/** One session on one line: its title, and at the end what needs saying about it, else when it was last talked to. */
export function SessionRow({ session, work, selected, renaming, actions, onSelect, onRenameSubmit, onRenameCancel }: {
  session: SessionSummary;
  /** The preset it runs as; one of the user's own is marked at the end. */
  work?: Work;
  selected: boolean;
  renaming: boolean;
  actions: RowActions;
  onSelect: () => void;
  onRenameSubmit?: (title: string) => void;
  onRenameCancel?: () => void;
}) {
  const tr = useT();
  const rowBtn = useRef<HTMLButtonElement>(null);
  const wasRenaming = useRef(false);
  useEffect(() => {
    if (wasRenaming.current && !renaming) rowBtn.current?.focus();
    wasRenaming.current = renaming;
  }, [renaming]);
  const title = sessionTitle(session, tr);
  const menuItems = () => sessionMenu(session, actions, tr);
  const context = useContextMenu(menuItems, tr("web.session_actions"));
  const state = rowState(session);
  const pending = Boolean(session.pending_interactions);
  const status = sessStatus(state, pending);
  const statusLabel = status === "idle" ? "" : tr(`web.sess.${status}`);
  const branch = branchOf(session);
  const own = ownWork(session, work);
  const elsewhere = session.running_in ? tr("web.sess.elsewhere") : "";
  const time = rowTime(session.talked_at);
  return <div className={`session-entry${selected ? " selected" : ""}`} data-session={renaming ? undefined : session.session_id}
    onContextMenu={renaming ? undefined : context.onContextMenu}>
    {renaming
      ? <div className="session-row renaming">
        <InlineRename value={title} label={tr("web.rename_prompt")} onSubmit={(next) => onRenameSubmit?.(next)} onCancel={() => onRenameCancel?.()} />
      </div>
      : <button ref={rowBtn} type="button" className={`session-row sess${selected ? " selected active" : ""}`}
        aria-current={selected ? "page" : undefined} aria-description={branch || undefined}
        onClick={onSelect} onDoubleClick={() => actions.onRenameStart?.(session)}>
        <span className="session-title s-title">{title}</span>
        <span className="s-side">
          {own && <WorkIcon work={own} />}
          {inWorktree(session) && <BranchIcon size={12} />}
          {statusLabel && <StateMark state={state} pending={pending} />}
          <span className={`st-label ${status}`}>{statusLabel || elsewhere || time}</span>
        </span>
      </button>}
    {!renaming && <span className="session-actions s-more">
      <MenuButton className="icon-button" label={tr("web.session_actions")} items={menuItems}><DotsIcon size={14} /></MenuButton>
    </span>}
    {context.menu}
  </div>;
}

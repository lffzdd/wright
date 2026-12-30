import { CaretDown, ChatCircle, FolderSimple, Plus } from "@phosphor-icons/react";
import type { WorkspaceRow } from "../../app/useWorkspaces";
import { useT } from "../../i18n";
import { shortPath } from "../session/session";
import { MenuButton, type MenuEntry } from "../ui/Menu";

export type Folders = {
  rows: WorkspaceRow[];
  current: string;
  /** The folder in use, also while it is on no list. */
  name: string;
  onPick: (projectId: string) => void;
  /** Goes on without a folder; missing where that place cannot be made. */
  onNone?: () => void;
  onAdd?: () => void;
};

/** The folder that a new conversation works in, or none for one that needs no files. */
export function FolderChoice({ rows, current, name, onPick, onNone, onAdd }: Folders) {
  const tr = useT();
  const chat = rows.find((row) => row.chat);
  const without = Boolean(chat && chat.project_id === current);
  const none = chat ? () => onPick(chat.project_id) : onNone;
  const items: MenuEntry[] = rows.filter((row) => !row.chat).map((row) => ({
    label: row.name, hint: shortPath(row.root), icon: <FolderSimple size={14} />,
    checked: row.project_id === current, disabled: row.exists === false, onSelect: () => onPick(row.project_id),
  }));
  if (onAdd) items.push({ label: tr("web.folder.other"), icon: <Plus size={14} />, onSelect: onAdd });
  if (none) {
    items.push("separator", {
      label: tr("web.folder.none"), hint: tr("web.folder.none_help"), icon: <ChatCircle size={14} />,
      checked: without, onSelect: none,
    });
  }
  return <MenuButton className="env-pill" label={tr("web.folder.choose")} title={tr("web.folder.choose")}
    align="start" wide items={items}>
    {without ? <ChatCircle size={13} /> : <FolderSimple size={13} />}
    <span className="env-pill-text">{without ? tr("web.folder.none") : name}</span><CaretDown size={10} weight="bold" />
  </MenuButton>;
}

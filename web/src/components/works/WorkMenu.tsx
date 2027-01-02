import { api } from "../../api";
import { downloadText } from "../../app/browser";
import { DEFAULT_WORK } from "../../app/useWorkEditor";
import type { Works } from "../../app/useWorks";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { confirmDialog } from "../ui/dialogs";
import { Icon } from "../ui/Icon";
import { MenuButton, type MenuEntry } from "../ui/Menu";

/** What can be done with a work as a whole. */
export function WorkMenu({ work, works, onStart, onEdit, onGone, onError, extra = [] }: {
  work: Work; works: Works; onStart: (id: string) => void; onEdit?: (id: string) => void; onGone?: () => void;
  onError: (error: unknown) => void;
  extra?: MenuEntry[];
}) {
  const tr = useT();
  const copy = async () => {
    const { description, icon, color, instructions, model, effort, blocks, works: fitted, starters } = work;
    const { knowledge, servers, skills, layout } = work;
    const name = tr("web.work.copy_name", { name: work.name });
    const values = {
      name, description, icon, color, instructions, model, effort, blocks, works: fitted, starters,
      knowledge, servers, skills, layout,
    };
    const made = await works.create(values);
    if (made) onEdit?.(made.id);
  };
  const share = async () => {
    try {
      const file = await api.shareWork(work.id);
      downloadText(file.file_name, file.text);
    } catch (error) { onError(error); }
  };
  const reset = async () => {
    const title = `${tr("web.work.reset")}?`;
    const message = tr("web.work.reset_help", { name: work.name });
    if (await confirmDialog({ title, message, confirmLabel: tr("web.work.reset"), danger: true })) await works.remove(work.id);
  };
  const remove = async () => {
    const title = tr("web.work.delete_title", { name: work.name });
    const message = tr("web.work.delete_help");
    if (!await confirmDialog({ title, message, confirmLabel: tr("web.work.delete"), danger: true })) return;
    onGone?.();
    await works.remove(work.id);
  };
  const items: MenuEntry[] = [
    { label: tr("web.work.use"), icon: <Icon name="chat" size={14} />, onSelect: () => onStart(work.id) },
    { label: tr("web.work.copy"), icon: <Icon name="copy" size={14} />, onSelect: () => { void copy(); } },
    ...(work.id === DEFAULT_WORK ? [] : [{ label: tr("web.work.export"), icon: <Icon name="download" size={14} />,
      onSelect: () => { void share(); } }]),
    ...(work.changed && work.builtin && work.id !== DEFAULT_WORK ? [{ label: tr("web.work.reset"), icon: <Icon name="retry" size={14} />,
      onSelect: () => { void reset(); } }] : []),
    ...(work.builtin ? [] : [{ label: tr("web.work.delete"), icon: <Icon name="trash" size={14} />, danger: true,
      onSelect: () => { void remove(); } }]),
    ...extra,
  ];
  return <MenuButton label={tr("web.work.more_named", { name: work.name })} items={items}><Icon name="dots" size={16} /></MenuButton>;
}

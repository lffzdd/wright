import { useContext } from "react";
import { useT } from "../../i18n";
import { onPhone } from "../../transport";
import { useContextMenu, type MenuEntry } from "../ui/Menu";
import { EditorLogo, editorLabel } from "./editorMeta";
import { OpenEditorContext } from "./openFile";

/** Only for files of the project: others have an absolute path. */
export function OpenInEditor({ path, line }: { path: string; line?: number }) {
  const tr = useT();
  const editor = useContext(OpenEditorContext);
  const canSwitch = (editor?.installed.length ?? 0) > 1;
  const menu = useContextMenu((): MenuEntry[] => {
    if (!editor) return [];
    return editor.installed.map((id) => ({
      label: tr("web.open_editor.in", { editor: editorLabel(tr, id) }),
      icon: <EditorLogo id={id} size={14} />,
      checked: id === editor.resolved,
      onSelect: () => editor.open(path, line, id),
    }));
  }, tr("web.open_editor"));
  if (!editor || onPhone() || /^([/~]|[A-Za-z]:)/.test(path)) return null;
  const resolvedName = editor.resolved ? editorLabel(tr, editor.resolved) : "";
  const baseLabel = resolvedName ? tr("web.open_editor.in", { editor: resolvedName }) : tr("web.open_editor");
  const tip = canSwitch ? `${baseLabel} · ${tr("web.open_editor.switch_hint")}` : baseLabel;
  return <>
    <button type="button" className="icon-button sm" onClick={() => editor.open(path, line)}
      onContextMenu={canSwitch ? menu.onContextMenu : undefined}
      aria-label={`${baseLabel} ${path}`} data-tip={tip} data-tip-pos="bottom">
      <EditorLogo id={editor.resolved} size={14} />
    </button>
    {canSwitch && menu.menu}
  </>;
}

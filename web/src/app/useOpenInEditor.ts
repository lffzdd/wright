import { useCallback, useMemo } from "react";
import { api } from "../api";
import { editorLabel, isEditorId } from "../components/code/editorMeta";
import type { OpenEditorAction } from "../components/code/openFile";
import { useT } from "../i18n";
import type { EditorDetectionView, EditorId } from "../types";

function editorReason(error: unknown, tr: ReturnType<typeof useT>): string {
  const raw = error instanceof Error ? error.message : String(error);
  const single = /^(.+) is not installed$/i.exec(raw);
  if (single) return tr("web.open_editor.not_installed", { editor: single[1] });
  const none = /^none of these editors is installed: (.+)$/i.exec(raw);
  if (none) return tr("web.open_editor.none_installed", { editors: none[1] });
  return raw;
}

/** Opens a file of the shown session in the person's code editor and reports the result via toast. */
export function useOpenInEditor(
  selected: string | null,
  projectId: string | null | undefined,
  editors: EditorDetectionView | undefined,
  onNotice: (message: string) => void,
): OpenEditorAction {
  const tr = useT();
  const resolved = editors?.resolved ?? null;
  const open = useCallback((path: string, line?: number, editor?: EditorId) => {
    if (!selected) return;
    api.openFile(selected, path, line, projectId, editor)
      .then((result) => {
        const used = isEditorId(result?.editor) ? result.editor : (editor ?? resolved);
        const name = used ? editorLabel(tr, used) : "";
        onNotice(name ? tr("web.open_editor.opened_in", { editor: name }) : tr("web.open_editor.opened"));
      })
      .catch((error) => { onNotice(tr("web.open_editor.failed", { reason: editorReason(error, tr) })); });
  }, [selected, projectId, resolved, onNotice, tr]);
  return useMemo(() => ({
    open,
    resolved,
    installed: editors?.installed ?? [],
  }), [open, resolved, editors?.installed]);
}

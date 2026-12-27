import { useCallback } from "react";
import { api } from "../api";
import { useT } from "../i18n";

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
  selected: string | null, projectId: string | null | undefined, onNotice: (message: string) => void,
) {
  const tr = useT();
  return useCallback((path: string, line?: number) => {
    if (!selected) return;
    api.openFile(selected, path, line, projectId)
      .then(() => { onNotice(tr("web.open_editor.opened")); })
      .catch((error) => { onNotice(tr("web.open_editor.failed", { reason: editorReason(error, tr) })); });
  }, [selected, projectId, onNotice, tr]);
}

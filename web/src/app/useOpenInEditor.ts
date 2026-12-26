import { useCallback } from "react";
import { api } from "../api";
import { useT } from "../i18n";

/** Opens a file of the shown session in the person's code editor; a failure is reported, as nothing else shows it. */
export function useOpenInEditor(
  selected: string | null, projectId: string | null | undefined, onError: (message: string) => void,
) {
  const tr = useT();
  return useCallback((path: string, line?: number) => {
    if (!selected) return;
    api.openFile(selected, path, line, projectId).catch((error) => {
      onError(tr("web.open_editor.failed", { reason: error instanceof Error ? error.message : String(error) }));
    });
  }, [selected, projectId, onError, tr]);
}

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../../../api";
import { presetOf, together, withTools } from "../../../../blocks";
import type { BlocksView, SettingScope } from "../../../../types";
import { messageOf } from "../resources";
import type { Run } from "../useRuntimeSettings";

/** The board of the settings. A change shows at once and is taken back when it cannot be saved. */
export function useBlocks(projectId: string | null, run: Run, onSaved: () => void) {
  const [view, setView] = useState<BlocksView | null>(null);
  const [error, setError] = useState("");
  const latest = useRef(0);
  const reload = useCallback(async () => {
    const request = ++latest.current;
    try {
      const next = await api.blocks(projectId);
      if (request === latest.current) { setView(Array.isArray(next?.blocks) ? next : null); setError(""); }
    } catch (reason) {
      if (request === latest.current) setError(messageOf(reason));
    }
  }, [projectId]);
  useEffect(() => { setView(null); void reload(); }, [reload]);

  const apply = async (edit: () => Promise<BlocksView>) => {
    const request = ++latest.current;
    const next = await run(edit);
    if (request !== latest.current) return;
    if (next) setView(next);
    else await reload();
    onSaved();
  };
  const scope: SettingScope = view?.source === "project" ? "project" : "user";
  return {
    view, error, reload, scope, projectId,
    /** The whole set, in the order of the board. */
    choose: (wanted: string[], where: SettingScope = scope) => {
      const on = together(view?.on ?? [], wanted);
      setView((current) => current && { ...current, on, preset: presetOf(current, on) });
      return apply(() => api.chooseBlocks(projectId, where, on));
    },
    switchTools: (names: string[], on: boolean) => {
      setView((current) => current && withTools(current, names, on));
      return apply(() => api.switchTools(projectId, names, on));
    },
    usePreset: (name: string) => apply(() => api.chooseBlocks(projectId, scope, [name])),
    /** What the other projects use applies here again. */
    leaveProject: () => apply(() => api.chooseBlocks(projectId, "project", null)),
    keep: (name: string, blocks: string[] | null) => apply(() => api.saveBlocks(projectId, name, blocks)),
  };
}
export type BlocksState = ReturnType<typeof useBlocks>;

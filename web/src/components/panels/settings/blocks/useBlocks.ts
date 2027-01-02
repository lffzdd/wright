import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../../../api";
import { useInTurn } from "../../../../app/useInTurn";
import { withTools } from "../../../../blocks";
import type { BlockPlace, BlocksView, RuntimeSettingsView, SettingScope } from "../../../../types";
import { messageOf } from "../resources";
import type { Run } from "../useRuntimeSettings";

/** The blocks of the default, which the settings hold.
 * A change shows at once and is taken back when it cannot be saved.
 * `model` is the one that they are used with: what they cost depends on it. */
export function useBlocks(projectId: string | null, run: Run, onSaved: () => void, model = "") {
  const [view, setView] = useState<BlocksView | null>(null);
  const [error, setError] = useState("");
  const latest = useRef(0);
  const inTurn = useInTurn();
  const reload = useCallback(async () => {
    const request = ++latest.current;
    try {
      const next = await api.blocks(projectId, model);
      if (request === latest.current) { setView(Array.isArray(next?.blocks) ? next : null); setError(""); }
    } catch (reason) {
      if (request === latest.current) setError(messageOf(reason));
    }
  }, [projectId, model]);
  useEffect(() => setView(null), [projectId]);
  useEffect(() => { void reload(); }, [reload]);

  const apply = async (edit: () => Promise<BlocksView>) => {
    const request = ++latest.current;
    const next = await inTurn(() => run(edit));
    if (request !== latest.current) return;
    if (next) setView(next);
    else await reload();
    onSaved();
  };
  const scope: SettingScope = view?.source === "project" ? "project" : "user";
  return {
    view, error, reload, scope, projectId, model,
    /** The whole set, in the order of the board. */
    choose: (on: string[], where: SettingScope = scope) => {
      setView((current) => current && { ...current, on, preset: "" });
      return apply(() => api.chooseBlocks(projectId, where, on, model));
    },
    /** Where each stands; null for how they come. */
    arrange: (columns: BlockPlace[][] | null) => {
      if (columns) setView((current) => current && { ...current, layout: columns, own_layout: true });
      return apply(() => api.arrangeBlocks(projectId, columns, model));
    },
    switchTools: (names: string[], on: boolean) => {
      setView((current) => current && withTools(current, names, on));
      return apply(() => api.switchTools(projectId, names, on, model));
    },
    /** Everything on, as it was to begin with. */
    reset: () => apply(() => api.chooseBlocks(projectId, scope, ["all"], model)),
    /** What the other projects use applies here again. */
    leaveProject: () => apply(() => api.chooseBlocks(projectId, "project", null, model)),
  };
}
export type BlocksState = ReturnType<typeof useBlocks>;

/** The settings that change which blocks are on, or what they cost. */
export function weighsOnBlocks(view: RuntimeSettingsView | null): string | undefined {
  const keys = ["memory.enabled", "knowledge.enabled", "images.model", "tools.disabled", "tools.web_search"];
  if (!view) return undefined;
  return JSON.stringify(view.settings.filter(({ key }) => keys.includes(key)).map(({ value }) => value));
}

import type { BlockPlace, BlocksView, SettingScope, ToolText } from "../types";
import { json, settingsPath } from "./request";

/** `model`: whose costs they are; without one, of the model in the settings. */
const blocksPath = (projectId: string | null, model: string, path: string) =>
  `${settingsPath(projectId)}/${path}${model ? `?${new URLSearchParams({ model })}` : ""}`;

/** The blocks an agent is put together from, as part of `api`. */
export const blocksApi = {
  blocks: (projectId: string | null, model = "") => json<BlocksView>(blocksPath(projectId, model, "blocks")),
  /** Block ids in the order of the board, or the name of a preset; null goes back to what applies otherwise. */
  chooseBlocks: (projectId: string | null, scope: SettingScope, blocks: string[] | null, model = "") => json<BlocksView>(
    blocksPath(projectId, model, "blocks"), { method: "PUT", body: JSON.stringify({ scope, blocks }) },
  ),
  /** For every project and preset; null goes back to how they come. */
  arrangeBlocks: (projectId: string | null, columns: BlockPlace[][] | null, model = "") => json<BlocksView>(
    blocksPath(projectId, model, "blocks/layout"), { method: "PUT", body: JSON.stringify({ columns }) },
  ),
  switchTools: (projectId: string | null, names: string[], on: boolean, model = "") => json<BlocksView>(
    blocksPath(projectId, model, "tools"), { method: "PUT", body: JSON.stringify({ names, on }) },
  ),
  toolText: (projectId: string | null, name: string) => json<ToolText>(
    `${settingsPath(projectId)}/tools/${encodeURIComponent(name)}`,
  ),
  blockPrompt: (projectId: string | null, id: string, model = "") => json<{ id: string; text: string }>(
    blocksPath(projectId, model, `blocks/${encodeURIComponent(id)}/prompt`),
  ),
  sessionBlocks: (id: string) => json<BlocksView>(`/api/v1/sessions/${id}/blocks`),
  /** From the next message on; null follows the settings again. `works`: the presets it can call on. */
  setSessionBlocks: (id: string, blocks: string[] | null, works?: string[]) => json<BlocksView>(
    `/api/v1/sessions/${id}/blocks`, { method: "PUT", body: JSON.stringify({ blocks, works }) },
  ),
};

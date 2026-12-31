import type { BlockPlace, BlocksView, SettingScope, ToolText } from "../types";
import { json, settingsPath } from "./request";

/** The blocks an agent is put together from, as part of `api`. */
export const blocksApi = {
  blocks: (projectId: string | null) => json<BlocksView>(`${settingsPath(projectId)}/blocks`),
  /** Block ids in the order of the board, or the name of a preset; null goes back to what applies otherwise. */
  chooseBlocks: (projectId: string | null, scope: SettingScope, blocks: string[] | null) => json<BlocksView>(
    `${settingsPath(projectId)}/blocks`, { method: "PUT", body: JSON.stringify({ scope, blocks }) },
  ),
  /** For every project and preset; null goes back to how they come. */
  arrangeBlocks: (projectId: string | null, columns: BlockPlace[][] | null) => json<BlocksView>(
    `${settingsPath(projectId)}/blocks/layout`, { method: "PUT", body: JSON.stringify({ columns }) },
  ),
  switchTools: (projectId: string | null, names: string[], on: boolean) => json<BlocksView>(
    `${settingsPath(projectId)}/tools`, { method: "PUT", body: JSON.stringify({ names, on }) },
  ),
  toolText: (projectId: string | null, name: string) => json<ToolText>(
    `${settingsPath(projectId)}/tools/${encodeURIComponent(name)}`,
  ),
  blockPrompt: (projectId: string | null, id: string) => json<{ id: string; text: string }>(
    `${settingsPath(projectId)}/blocks/${encodeURIComponent(id)}/prompt`,
  ),
  sessionBlocks: (id: string) => json<BlocksView>(`/api/v1/sessions/${id}/blocks`),
  /** From the next message on; null follows the settings again. */
  setSessionBlocks: (id: string, blocks: string[] | null) => json<BlocksView>(
    `/api/v1/sessions/${id}/blocks`, { method: "PUT", body: JSON.stringify({ blocks }) },
  ),
};

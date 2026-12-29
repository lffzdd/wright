import { DraftBlocksPill } from "../components/composer/BlocksPill";
import type { SectionId } from "../components/panels/settings/entries";
import type { ReasoningEffort, RuntimeSettingsView, Work } from "../types";
import type { useDrafts } from "./useDrafts";

/** What the composer of the new-session screen shows and changes: choices kept until the session exists. */
export function draftComposer(
  { draftPolicy, chooseDraftPolicy }: Pick<ReturnType<typeof useDrafts>, "draftPolicy" | "chooseDraftPolicy">,
  projectId: string | null, defaultModel: string, view: RuntimeSettingsView | null,
  openSettings: (section: SectionId) => void, onError: (error: unknown) => void,
  work: Work, onEditWork?: () => void,
) {
  return {
    projectId, currentModel: draftPolicy.model || work.model || defaultModel, modelOverview: view?.models,
    interactionMode: draftPolicy.interaction_mode, permissionMode: draftPolicy.permission_mode,
    onManageModels: () => openSettings("models"),
    onModel: (model: string) => chooseDraftPolicy({ model }),
    onEffort: (effort: ReasoningEffort) => chooseDraftPolicy({ effort }),
    onPolicy: async (body: { interaction_mode?: string; permission_mode?: string }) => chooseDraftPolicy(body),
    blocks: <DraftBlocksPill projectId={projectId} chosen={draftPolicy.blocks} own={work.blocks ?? undefined}
      settings={view} onError={onError}
      onChoose={(blocks) => chooseDraftPolicy({ blocks })} 
      onManage={(work.blocks && onEditWork) || (() => openSettings("blocks"))} />,
  };
}

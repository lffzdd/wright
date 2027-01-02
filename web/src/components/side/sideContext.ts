import { createContext } from "react";
import type { SideChats } from "../../app/useSideChats";
import type { ModelOverview, RuntimeSettingsView } from "../../types";

/** What a side conversation takes from the console around it. */
export type SideSettings = {
  projectId: string | null;
  models: string[];
  modelOverview?: ModelOverview;
  view?: RuntimeSettingsView | null;
  sendWithModifier: boolean;
  onManageModels: () => void;
  onViewChanges: () => void;
};

/** The side conversations of the open session; null where there is none. */
export const SideChatContext = createContext<{ chats: SideChats; settings: SideSettings } | null>(null);

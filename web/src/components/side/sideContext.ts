import { createContext } from "react";
import type { SideChat } from "../../app/useSideChat";
import type { ModelOverview } from "../../types";

/** What the side conversation takes from the console around it. */
export type SideSettings = {
  projectId: string | null;
  models: string[];
  modelOverview?: ModelOverview;
  sendWithModifier: boolean;
  onManageModels: () => void;
  onViewChanges: () => void;
};

/** The side conversation of the open session; null where there is none. */
export const SideChatContext = createContext<{ chat: SideChat; settings: SideSettings } | null>(null);

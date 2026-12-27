import { useContext, useLayoutEffect, useState } from "react";
import { newSideId } from "../../app/useSideChats";
import { useT } from "../../i18n";
import type { SideSummary } from "../../types";
import { currentSide, type TabId } from "../inspector/panelTabs";
import type { InspectorTabsState } from "../inspector/useInspectorTabs";
import { confirmDialog } from "../ui/dialogs";
import { SideChatContext } from "./sideContext";

const NONE: SideSummary[] = [];

/** The side conversations as the panel's tabs: opening, closing and deleting them. */
export function useSidePanels(sessionId: string, tabs: InspectorTabsState) {
  const tr = useT();
  const chats = useContext(SideChatContext)?.chats;
  const [focusRequest, setFocusRequest] = useState(0);
  const shown = currentSide(tabs.layout);
  const current = chats?.current;
  useLayoutEffect(() => { if (current) current.current = shown; }, [current, shown]);
  const newTab = (): TabId => `aside:${newSideId(sessionId)}`;
  return {
    list: chats?.sides ?? NONE, focusRequest, newTab,
    rename: (sideId: string, title: string) => chats?.rename(sideId, title),
    /** The one looked at last, or a new one, with the cursor in its box. */
    show: (id?: TabId) => {
      tabs.show(id ?? (shown ? `aside:${shown}` : newTab()));
      setFocusRequest((count) => count + 1);
    },
    close: (sideId: string) => {
      tabs.close(`aside:${sideId}`);
      chats?.leave(sideId);
    },
    remove: async (sideId: string) => {
      const ok = await confirmDialog({
        title: tr("web.aside.delete_title"), message: tr("web.aside.delete_help"),
        confirmLabel: tr("web.delete_session"), danger: true,
      });
      if (!ok) return;
      tabs.close(`aside:${sideId}`);
      chats?.remove(sideId);
    },
  };
}

export type SidePanels = ReturnType<typeof useSidePanels>;

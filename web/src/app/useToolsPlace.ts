import { useState } from "react";
import { isToolsTab, type Place, type SectionId } from "../components/panels/settings/entries";
import type { ToolsPlace } from "../components/panels/tools/ToolsPage";
import { onPhone } from "../transport";

/** Goes to where something is set: a part of the settings, or a tab of the page of the tools. */
export function useToolsPlace(openSettings: (section?: SectionId) => void, showTools: () => void) {
  const [toolsPlace, setToolsPlace] = useState<ToolsPlace>({ tab: "tools", visit: 0 });
  const openPlace = (place?: Place, group?: string) => {
    if (!place || !isToolsTab(place)) { openSettings(place); return; }
    // The settings say that this is not on a phone.
    if (onPhone()) { openSettings("general"); return; }
    setToolsPlace((before) => ({ tab: place, group, visit: before.visit + 1 }));
    showTools();
  };
  return { tools: { place: toolsPlace, onPlace: setToolsPlace }, openPlace };
}

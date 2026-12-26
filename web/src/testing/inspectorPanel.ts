import { fireEvent } from "@testing-library/react";
import type { InspectorTab } from "../components/inspector/panelTabs";

const inspector = () => document.getElementById("workspace-inspector")!;

/** What the inspector shows, by its tab. */
export const shownPanel = () => inspector().querySelector('[role="tab"][aria-selected="true"] .panel-tab-label')?.textContent;

/** Goes to a panel the way a person does: its tab, or else the card on the overview that opens it. */
export function openPanel(tab: InspectorTab) {
  const opened = inspector().querySelector(`[role="tab"][data-tab="${tab}"]`);
  if (opened) { fireEvent.click(opened); return; }
  fireEvent.click(inspector().querySelector('[role="tab"][data-tab="task"]')!);
  fireEvent.click(inspector().querySelector(`button[data-panel="${tab}"]`)!);
}

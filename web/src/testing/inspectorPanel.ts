import { fireEvent } from "@testing-library/react";
import type { InspectorTab } from "../components/inspector/InspectorHead";

const inspector = () => document.getElementById("workspace-inspector")!;

/** What the inspector shows, by its heading. */
export const shownPanel = () => inspector().querySelector(".inspector-head h2")?.textContent;

/** Goes to a panel the way a person does: back to the cards, then through the card that opens it. */
export function openPanel(tab: InspectorTab) {
  const back = inspector().querySelector('.inspector-head [aria-label="Back to overview"]');
  if (back) fireEvent.click(back);
  if (tab !== "task") fireEvent.click(inspector().querySelector(`button[data-panel="${tab}"]`)!);
}

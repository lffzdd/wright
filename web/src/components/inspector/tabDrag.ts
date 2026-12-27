import type { TabId } from "./panelTabs";

const TAB = Symbol("panel tab");

/** What a dragged tab carries, so nothing else that is dragged is taken for one. */
export const tabData = (id: TabId) => ({ [TAB]: id });
export const draggedTab = (data: Record<string | symbol, unknown>) => (data[TAB] as TabId | undefined) ?? null;

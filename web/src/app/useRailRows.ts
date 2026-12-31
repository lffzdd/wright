import type { MouseEvent } from "react";
import { useContextMenu } from "../components/ui/Menu";
import { useT } from "../i18n";
import type { RuntimeSettingsView } from "../types";
import { useCapabilityCounts } from "./useCapabilityCounts";

export const RAIL_ROWS = ["tools", "works", "schedules", "memory", "knowledge"] as const;
export type RailTarget = (typeof RAIL_ROWS)[number];
const TO_BEGIN_WITH: readonly RailTarget[] = ["tools", "works", "schedules"];
const PHONE_ROWS: readonly RailTarget[] = ["schedules"];
/** A row goes with its feature. */
const NEEDS: Partial<Record<RailTarget, string>> = { memory: "memory.enabled", knowledge: "knowledge.enabled" };

/** Which pages the sidebar leads to. A right click on it changes that. A phone reaches only what it can change. */
export function useRailRows({ layout, settingsView, phone, selectedProjectId, away }: {
  /** ``sidebarRows`` is null until the user chose. */
  layout: { sidebarRows: string[] | null; chooseSidebarRows: (rows: string[]) => void };
  settingsView: RuntimeSettingsView | null; phone: boolean; selectedProjectId: string;
  /** Something else covers the conversation; the counts are read again when it is gone. */
  away: boolean;
}) {
  const tr = useT();
  const wanted = layout.sidebarRows ?? TO_BEGIN_WITH;
  const there = RAIL_ROWS.filter((row) => (
    !NEEDS[row] || settingsView?.settings?.find(({ key }) => key === NEEDS[row])?.value !== false));
  const { menu, onContextMenu } = useContextMenu(() => [
    { section: tr("web.nav.choose") },
    ...there.map((row) => {
      const on = wanted.includes(row);
      return { label: tr(`web.${row}`), on, onSelect: () => layout.chooseSidebarRows(
        RAIL_ROWS.filter((other) => (other === row ? !on : wanted.includes(other)))) };
    }),
  ], tr("web.nav.choose"));
  const rows = phone ? PHONE_ROWS : there.filter((row) => wanted.includes(row));
  return {
    rows, ...useCapabilityCounts(selectedProjectId, away, rows.includes("memory")),
    menu,
    onContextMenu: phone ? undefined : (event: MouseEvent) => {
      // A conversation has a menu of its own, and so does text that is being typed.
      if (!event.defaultPrevented && !(event.target as Element).closest("input, textarea")) onContextMenu(event);
    },
  };
}

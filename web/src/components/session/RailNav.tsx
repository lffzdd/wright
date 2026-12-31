import { BookOpen, Brain, Clock, Cube, Toolbox } from "@phosphor-icons/react";
import type { CapabilityCounts } from "../../app/useCapabilityCounts";
import type { RailTarget } from "../../app/useRailRows";
import { useT } from "../../i18n";

const ICONS = { tools: Toolbox, works: Cube, schedules: Clock, memory: Brain, knowledge: BookOpen };

/** The pages under the conversations. */
export function RailNav({ rows, page, counts, onPage, onSettings }: {
  rows: readonly RailTarget[]; page: string | null; counts: CapabilityCounts;
  onPage: (page: "tools" | "works" | "schedules") => void; onSettings: (section: "memory" | "knowledge") => void;
}) {
  const tr = useT();
  // Memory and knowledge are parts of the settings; the others take the place of the conversation.
  const open = (target: RailTarget) => {
    if (target === "memory" || target === "knowledge") onSettings(target); else onPage(target);
  };
  return rows.map((target) => {
    const NavIcon = ICONS[target];
    const count = target === "memory" || target === "schedules" ? counts[target] : null;
    const here = page === target || (target === "works" && page === "workbench");
    return <button key={target} type="button" className={`nav-row${here ? " selected" : ""}`}
      aria-current={here ? "page" : undefined} onClick={() => open(target)}>
      <NavIcon size={14} />{tr(`web.${target}`)}
      {count !== null && count > 0 && <span className="nav-count">{count}</span>}
    </button>;
  });
}

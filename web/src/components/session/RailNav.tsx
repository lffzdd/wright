import { Brain, Clock, PuzzlePiece } from "@phosphor-icons/react";
import type { CapabilityCounts } from "../../app/useCapabilityCounts";
import { useT } from "../../i18n";

const ROWS = [["memory", Brain], ["skills", PuzzlePiece], ["schedules", Clock]] as const;
export type RailTarget = (typeof ROWS)[number][0];

/** The pages under the conversations. A phone reaches only what it can change. */
export function RailNav({ page, counts, phone, onOpen }: {
  page: string | null; counts: CapabilityCounts; phone: boolean; onOpen: (target: RailTarget) => void;
}) {
  const tr = useT();
  return ROWS.filter(([target]) => !phone || target === "schedules").map(([target, NavIcon]) => {
    const count = counts[target];
    return <button key={target} type="button" className={`nav-row${page === target ? " selected" : ""}`}
      aria-current={page === target ? "page" : undefined} onClick={() => onOpen(target)}>
      <NavIcon size={14} />{tr(`web.${target}`)}
      {count !== null && count > 0 && <span className="nav-count">{count}</span>}
    </button>;
  });
}

import { CaretDown } from "@phosphor-icons/react";
import { useState, type ReactNode } from "react";
import { useT } from "../../i18n";
import type { SessionSummary } from "../../types";
import type { DateGroup } from "./session";
import { isWorking } from "./sessionState";

const FOLDED_KEY = "wright.sidebar.folded";

function storedFolds(): string[] {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(FOLDED_KEY) ?? "[]");
    return Array.isArray(stored) ? stored.filter((one) => typeof one === "string") : [];
  } catch {
    return [];
  }
}

/** Which groups of the list are folded, kept in this browser. */
export function useFoldedGroups() {
  const [folded, setFolded] = useState(storedFolds);
  const toggle = (group: DateGroup) => {
    const now = storedFolds();
    const next = now.includes(group) ? now.filter((one) => one !== group) : [...now, group];
    localStorage.setItem(FOLDED_KEY, JSON.stringify(next));
    setFolded(next);
  };
  return { isFolded: (group: DateGroup) => folded.includes(group), toggle };
}

/** The heading of a group, all of it a button that folds the group. */
export function GroupHead({ label, open, count, onToggle }: {
  label: string;
  open: boolean;
  /** How many are in it, said while it is folded. */
  count?: number;
  onToggle: () => void;
}) {
  return <button type="button" className="sb-group sb-fold" aria-expanded={open} onClick={onToggle}>
    <span>{label}</span>
    <CaretDown size={10} weight="bold" aria-hidden="true" />
    {!open && count !== undefined && <span className="sb-count">{count}</span>}
  </button>;
}

/** One group of sessions. Folded, it still shows the one on screen and those that are working or waiting. */
export function SessionGroup({ group, sessions, selected, open, onToggle, row }: {
  group: DateGroup;
  sessions: SessionSummary[];
  selected: string | null;
  open: boolean;
  onToggle: () => void;
  row: (session: SessionSummary) => ReactNode;
}) {
  const label = useT()(`web.group.${group}`);
  const shown = open ? sessions : sessions.filter((one) => one.session_id === selected || isWorking(one));
  return <section className="sb-section" aria-label={label}>
    <GroupHead label={label} open={open} count={sessions.length} onToggle={onToggle} />
    {shown.map(row)}
  </section>;
}

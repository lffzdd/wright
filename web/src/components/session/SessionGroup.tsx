import { CaretDown } from "@phosphor-icons/react";
import { useRef, useState, type ReactNode } from "react";
import { useT } from "../../i18n";
import type { SessionSummary } from "../../types";
import type { DateGroup } from "./session";
import { isWorking } from "./sessionState";

const FOLDED_KEY = "wright.sidebar.folded";
/** So many of a group are listed at first. */
const FIRST = 6;
/** Fewer left over than this are listed too: they take no more room than the line that would stand for them. */
const WORTH_HIDING = 3;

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
    {!open && count !== undefined && <span className="sb-count">{count}</span>}
    <CaretDown size={10} weight="bold" aria-hidden="true" />
  </button>;
}

/**
 * One group of sessions: the newest few, and the rest on request. Folded or cut short, it still shows the one on
 * screen and those that are working or waiting.
 */
export function SessionGroup({ group, sessions, selected, open, onToggle, row }: {
  group: DateGroup;
  sessions: SessionSummary[];
  selected: string | null;
  open: boolean;
  onToggle: () => void;
  row: (session: SessionSummary) => ReactNode;
}) {
  const tr = useT();
  const label = tr(`web.group.${group}`);
  const [all, setAll] = useState(false);
  const long = sessions.length >= FIRST + WORTH_HIDING;
  const listed = long && !all ? FIRST : sessions.length;
  const shown = sessions.filter((one, index) => (
    (open && index < listed) || one.session_id === selected || isWorking(one)));
  const next = open && long && !all ? sessions.find((one) => !shown.includes(one)) : undefined;
  const section = useRef<HTMLElement>(null);
  /** Before the group gets shorter: back to its start when that has scrolled away, or the list would jump. */
  const toStart = () => {
    const top = section.current?.getBoundingClientRect().top ?? 0;
    const list = section.current?.parentElement?.getBoundingClientRect().top ?? 0;
    if (top < list) section.current?.scrollIntoView({ block: "start" });
  };
  return <section className="sb-section" aria-label={label} ref={section}>
    <div className="sb-head">
      <GroupHead label={label} open={open} count={sessions.length} onToggle={() => { toStart(); onToggle(); }} />
      {open && long && <button type="button" className="sb-more" aria-pressed={all}
        onClick={() => { if (all) toStart(); setAll(!all); }}>
        {all ? tr("web.group.fewer", { count: FIRST }) : tr("web.group.all", { count: sessions.length })}
      </button>}
    </div>
    {shown.map(row)}
    {/* A glimpse of the next one says that there are more. The heading's button does the same for the keyboard. */}
    {next && <div className="sb-peek" aria-hidden="true">
      <div inert>{row(next)}</div>
      <button type="button" tabIndex={-1} title={tr("web.group.all", { count: sessions.length })} onClick={() => setAll(true)} />
    </div>}
  </section>;
}

import type { ReactNode } from "react";
import { useT } from "../../i18n";
import type { SessionSummary } from "../../types";
import { rowTime, sessionTitle } from "../session/session";
import { Icon, type IconName } from "../ui/Icon";
import { SECTIONS, TOOL_TABS, type Place } from "./settings/entries";

/** One thing the palette can do; ``run`` is what a click or Enter does. */
export type PaletteEntry = { key: string; icon: ReactNode; label: string; detail?: string; run: () => void };
export type PaletteGroup = { title: string; entries: PaletteEntry[] };

const RECENT_SHOWN = 6;
const MATCHES_SHOWN = 5;
const RESULT_ICONS: Record<string, IconName> = { task: "clock", content: "list", symbol: "zap" };

const icon = (name: IconName) => <Icon name={name} size={15} />;

/** A search result in words; the icon tells what kind of thing it is. */
export function resultEntry(item: Record<string, unknown>, index: number, run: () => void): PaletteEntry {
  const path = String(item.path ?? item.name ?? item.title ?? item.id ?? index);
  return {
    key: `${path}-${index}`, icon: icon(RESULT_ICONS[String(item.kind)] ?? "file"),
    label: item.line ? `${path}:${item.line}` : path,
    detail: typeof item.text === "string" ? item.text.trim().slice(0, 80) : undefined, run,
  };
}

/** What the palette offers without asking the server: recent sessions and actions, then whatever matches. */
export function useOwnEntries({ query, sessions, current, openSession, openSettings, newSession }: {
  query: string;
  sessions: SessionSummary[];
  current: string | null;
  openSession?: (sessionId: string) => void;
  openSettings?: (section?: Place) => void;
  newSession?: () => void;
}): PaletteGroup[] {
  const tr = useT();
  const wanted = query.trim().toLowerCase();
  const matches = (text: string) => text.toLowerCase().includes(wanted);
  const recent = sessions
    .filter((session) => (wanted ? matches(sessionTitle(session, tr)) : session.session_id !== current))
    .sort((a, b) => (Date.parse(b.talked_at ?? "") || Infinity) - (Date.parse(a.talked_at ?? "") || Infinity))
    .slice(0, wanted ? MATCHES_SHOWN : RECENT_SHOWN);
  const actions: PaletteEntry[] = [];
  const offer = (key: string, name: IconName, label: string, run?: () => void) => {
    if (run && matches(label)) actions.push({ key, icon: icon(name), label, run });
  };
  offer("new", "plus", tr("web.new_task"), newSession);
  offer("settings", "sliders", tr("web.settings"), openSettings && (() => openSettings()));
  if (wanted && openSettings) {
    for (const section of [...SECTIONS, ...TOOL_TABS]) {
      const label = tr(`web.settings.section.${section}`);
      if (matches(`${tr("web.settings")} ${label}`)) {
        actions.push({ key: section, icon: icon("sliders"), label, run: () => openSettings(section) });
      }
    }
  }
  const groups = [
    { title: tr("web.recent_tasks"), entries: openSession ? recent.map((session) => ({
      key: session.session_id, icon: icon("clock"), label: sessionTitle(session, tr),
      detail: rowTime(session.talked_at), run: () => openSession(session.session_id),
    })) : [] },
    { title: tr("web.panel.actions"), entries: actions },
  ];
  return groups.filter((group) => group.entries.length > 0);
}

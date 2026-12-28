import { useSyncExternalStore } from "react";
import { desktopApp } from "../../../app/desktop";
import { localPageUrl } from "../localPage";

/** Only the desktop app can show a website: a frame in a browser is refused by most of them. */
export const showsWebsites = () => desktopApp() !== undefined;

/** The address of a website, from what a person types ("example.com/docs") or a link. */
export function websiteUrl(text: string): string | null {
  const typed = text.trim();
  if (!typed || /\s/.test(typed) || localPageUrl(typed)) return null;
  const named = /^[a-z][a-z\d+.-]*:\/\//i.test(typed);
  try {
    const url = new URL(named ? typed : `https://${typed}`);
    if (!/^https?:$/.test(url.protocol)) return null;
    if (!named && !url.hostname.includes(".")) return null;
    // A device in the local network rarely has a certificate.
    if (!named && /^[\d.]+$/.test(url.hostname)) url.protocol = "http:";
    return url.href;
  } catch { return null; }
}

/** What a tab with a website shows; the address it was opened with stays its id. */
export type Visit = { title: string; url: string };
const visits = new Map<string, Visit>();
const listeners = new Set<() => void>();

export function setVisit(opened: string, visit: Visit): void {
  const now = visits.get(opened);
  if (now?.title === visit.title && now.url === visit.url) return;
  visits.set(opened, visit);
  for (const listener of listeners) listener();
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};
let version = 0;
subscribe(() => { version += 1; });

/** Looks up what the tabs show, and draws anew when that changes. */
export function useVisits(): (opened: string) => Visit | undefined {
  useSyncExternalStore(subscribe, () => version);
  return (opened) => visits.get(opened);
}

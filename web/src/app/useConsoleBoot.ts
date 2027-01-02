import { useEffect, useEffectEvent, useState } from "react";
import { api, ApiError, bootstrap, takeStartSession } from "../api";
import { signedOutText } from "./signedOut";
import { consoleSettings } from "./consoleSettings";
import type { useConsolePreferences } from "./useConsolePreferences";
import type { useDrafts } from "./useDrafts";
import { focusComposer, MESSAGE_BOX } from "./useWorkspaceLayout";
import { restorableRun, restorableSession, type useSessionList } from "./useSessionList";
import type { useWorkspaces } from "./useWorkspaces";

function startFailure(error: unknown): string {
  if (error instanceof ApiError && error.status === 401) return signedOutText();
  return error instanceof Error ? error.message : String(error);
}

/**
 * Loads the console once: preferences, the launch project, registered
 * projects and settings, then reopens the session last viewed (when the
 * restore setting allows). A session named in the address goes first, and what the person
 * picked while this was loading goes before both. `booted` turns true when that is done; from then
 * on the session list refreshes every few seconds.
 */
export function useConsoleBoot({ preferences, workspaces, list, drafts, setProject, setFatal }: {
  preferences: ReturnType<typeof useConsolePreferences>;
  workspaces: ReturnType<typeof useWorkspaces>;
  list: ReturnType<typeof useSessionList>;
  drafts: ReturnType<typeof useDrafts>;
  setProject: (project: Record<string, unknown>) => void;
  setFatal: (message: string) => void;
}) {
  const [booted, setBooted] = useState(false);
  const boot = useEffectEvent(async (cancelled: () => boolean) => {
    await bootstrap();
    if (cancelled()) return;
    const [prefs, project, registry, runtimeSettings] = await Promise.all([
      api.preferences().catch(() => null),
      api.project(),
      api.workspaces().catch(() => null),
      api.runtimeSettings(null).catch(() => null),
    ]);
    if (cancelled()) return;
    preferences.setSettingsView(runtimeSettings);
    if (prefs) preferences.applyPreferences(prefs);
    setProject(project);
    // New drafts start from the user's defaults (Settings → Permissions).
    drafts.setDefaultExecution(project.default_execution === "host" ? "host" : "sandbox");
    if (typeof project.default_permission_mode === "string") drafts.setDefaultPermission(project.default_permission_mode);
    workspaces.setLaunchProject(project);
    if (registry) workspaces.applyRegistry(registry);
    // The composer starts anew for the project; someone already typing keeps the text and the cursor.
    const typing = Boolean(document.activeElement?.closest(MESSAGE_BOX));
    drafts.adoptLocalDraft(`draft:${workspaces.projectKey()}`);
    const items = await list.refreshSessions();
    if (cancelled()) return;
    const started = takeStartSession();
    if (list.viewChosen()) {
      setBooted(true);
      return;
    }
    if (started) {
      list.showSession(started, true);
      setBooted(true);
      return;
    }
    const restore = consoleSettings(runtimeSettings).restoreSession;
    const run = restore ? await restorableRun(items, workspaces.projectKey()) : undefined;
    if (cancelled() || list.viewChosen()) {
      setBooted(!cancelled());
      return;
    }
    const match = run ?? (restore ? restorableSession(items, workspaces.projectKey()) : undefined);
    if (match) list.showSession(match.session_id, Boolean(match.active));
    else list.showDraft();
    setBooted(true);
    if (typing && !match) focusComposer();
  });
  useEffect(() => {
    document.documentElement.classList.add("dark");
    let cancelled = false;
    boot(() => cancelled).catch((error) => { if (!cancelled) setFatal(startFailure(error)); });
    return () => { cancelled = true; };
  }, [setFatal]);

  // The address of a restarted Wright, opened in this tab, changes only the fragment, which loads nothing.
  // Signed in again, the page reconnects by itself, with what was typed still there.
  const signInAgain = useEffectEvent(async () => {
    const signedIn = await bootstrap();
    // On a phone a notification names the session it is about in the address.
    const started = signedIn && !booted ? "" : takeStartSession();
    if (!signedIn && !started) return;
    if (!booted) {
      location.reload();
      return;
    }
    setFatal("");
    if (started) list.showSession(started, true);
  });
  useEffect(() => {
    const opened = () => { signInAgain().catch((error) => setFatal(startFailure(error))); };
    window.addEventListener("hashchange", opened);
    return () => window.removeEventListener("hashchange", opened);
  }, [setFatal]);

  // Once loaded, keep the session list fresh so other windows' changes show up.
  const { refreshSessions } = list;
  useEffect(() => {
    if (!booted) return;
    const timer = window.setInterval(() => refreshSessions().catch(() => undefined), 5_000);
    return () => window.clearInterval(timer);
  }, [booted, refreshSessions]);
  return booted;
}

import { useEffect, useEffectEvent, useState } from "react";
import { api, bootstrap } from "../api";
import { consoleSettings } from "./consoleSettings";
import type { useConsolePreferences } from "./useConsolePreferences";
import type { useDrafts } from "./useDrafts";
import { restorableSession, type useSessionList } from "./useSessionList";
import type { useWorkspaces } from "./useWorkspaces";

/**
 * Loads the console once: preferences, the launch project, registered
 * projects and settings, then reopens the session last viewed (when the
 * restore setting allows). `booted` turns true when that is done; from then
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
    const items = await list.refreshSessions();
    if (cancelled()) return;
    const restore = consoleSettings(runtimeSettings).restoreSession;
    const match = restore ? restorableSession(items, workspaces.projectKey()) : undefined;
    if (match) list.showSession(match.session_id, Boolean(match.active));
    else list.showDraft();
    setBooted(true);
  });
  useEffect(() => {
    document.documentElement.classList.add("dark");
    let cancelled = false;
    boot(() => cancelled).catch((error) => { if (!cancelled) setFatal(String(error)); });
    return () => { cancelled = true; };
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

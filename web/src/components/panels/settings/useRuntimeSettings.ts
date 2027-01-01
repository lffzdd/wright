import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import type { EditorDetectionView, EditorId, RuntimeSetting, RuntimeSettingsView, SettingScope } from "../../../types";
import { isEditorId } from "../../code/editorMeta";
import type { Notice } from "../shared";

export type { Notice };

function asEditors(value: unknown): EditorDetectionView | undefined {
  const candidate = value as Partial<EditorDetectionView> | null | undefined;
  if (!candidate || !Array.isArray(candidate.installed)) return undefined;
  return {
    resolved: isEditorId(candidate.resolved) ? candidate.resolved : null,
    auto: isEditorId(candidate.auto) ? candidate.auto : null,
    installed: candidate.installed.filter((id): id is EditorId => isEditorId(id)),
  };
}

/** Accept only a well-formed view, so an old server or a stub cannot break the page. */
export function asView(value: unknown): RuntimeSettingsView | null {
  const candidate = value as Partial<RuntimeSettingsView> | null;
  if (!candidate || !Array.isArray(candidate.settings) || !candidate.paths || typeof candidate.paths.user !== "string") return null;
  const models = candidate.models;
  const wellFormed = models && Array.isArray(models.providers) && Array.isArray(models.models) && models.config;
  const chatgpt = candidate.chatgpt;
  const chatgptOk = chatgpt && typeof chatgpt.connected === "boolean" && typeof chatgpt.sharing === "boolean";
  const app = candidate.app;
  const appOk = app && typeof app.version === "string" && typeof app.platform === "string";
  return {
    app: appOk ? { version: app.version, platform: app.platform } : undefined,
    paths: candidate.paths,
    settings: candidate.settings,
    warnings: Array.isArray(candidate.warnings) ? candidate.warnings : [],
    models: wellFormed ? { ...models, templates: Array.isArray(models.templates) ? models.templates : [] } : undefined,
    chatgpt: chatgptOk ? {
      connected: chatgpt.connected,
      sharing: chatgpt.sharing,
      email: typeof chatgpt.email === "string" ? chatgpt.email : "",
      usage_url: typeof chatgpt.usage_url === "string" ? chatgpt.usage_url : "",
    } : undefined,
    editors: asEditors(candidate.editors),
    environment: Array.isArray(candidate.environment) ? candidate.environment : [],
  };
}

/** Whether no provider was connected when Settings opened. Kept until they close, so no card moves meanwhile. */
export function useProvidersFirst(view: RuntimeSettingsView | null, shown: boolean): boolean {
  const [first, setFirst] = useState<boolean>();
  if (!shown && first !== undefined) setFirst(undefined);
  if (shown && first === undefined && view?.models) setFirst(!view.models.providers.some(({ status }) => status === "ready")
    || view.models.providers.some(({ status }) => status === "key_refused"));
  return first ?? false;
}

/** Runs one save at a time and reports it in the page header. */
export type Run = <T>(work: () => Promise<T>, options?: { success?: boolean }) => Promise<T | undefined>;

export function useSaveStatus(): { notice: Notice; run: Run; report: (notice: Notice) => void } {
  const tr = useT();
  const [notice, setNotice] = useState<Notice>({ tone: "idle", text: "" });
  const generation = useRef(0);
  const timeout = useRef<number | undefined>(undefined);
  useEffect(() => () => {
    // A save that ends later has nothing to report to.
    generation.current += 1;
    window.clearTimeout(timeout.current);
  }, []);
  const run: Run = async (work, { success = true } = {}) => {
    const request = ++generation.current;
    window.clearTimeout(timeout.current);
    setNotice((current) => current.tone === "error" ? { tone: "idle", text: "" } : current);
    timeout.current = window.setTimeout(() => {
      if (request === generation.current) setNotice({ tone: "busy", text: tr("web.saving") });
    }, 150);
    try {
      const result = await work();
      if (request === generation.current) {
        window.clearTimeout(timeout.current);
        setNotice(success ? { tone: "ok", text: tr("web.saved") } : { tone: "idle", text: "" });
        if (success) timeout.current = window.setTimeout(() => setNotice({ tone: "idle", text: "" }), 1500);
      }
      return result;
    } catch (error) {
      if (request === generation.current) {
        window.clearTimeout(timeout.current);
        setNotice({ tone: "error", text: error instanceof Error ? error.message : String(error) });
      }
      return undefined;
    }
  };
  return { notice, run, report: setNotice };
}

export type RuntimeSettingsState = {
  view: RuntimeSettingsView | null;
  error: string;
  save: (key: string, value: unknown, scope: SettingScope) => Promise<boolean>;
  /** The fresh view, or null when it could not be read or a later request took over. */
  reload: () => Promise<RuntimeSettingsView | null>;
  item: (key: string) => RuntimeSetting | undefined;
};

/**
 * Typed runtime settings from ~/.wright/settings.json and the project's
 * .wright/settings.json. The server applies the layer rules; each row picks
 * the file it writes to.
 */
export function useRuntimeSettings(
  projectId: string | null, run: Run, onSaved?: (view: RuntimeSettingsView) => void,
): RuntimeSettingsState {
  const [view, setView] = useState<RuntimeSettingsView | null>(null);
  const [error, setError] = useState("");
  const generation = useRef(0);
  // Every fresh view also reaches the rest of the app, so the composer's model menu follows provider changes.
  const saved = useRef(onSaved);
  useEffect(() => { saved.current = onSaved; });
  const reload = useCallback(async () => {
    const request = ++generation.current;
    try {
      const next = await api.runtimeSettings(projectId);
      if (request === generation.current) {
        const fresh = asView(next);
        setView(fresh);
        setError("");
        if (fresh) saved.current?.(fresh);
        return fresh;
      }
    } catch (reason) {
      if (request === generation.current) setError(reason instanceof Error ? reason.message : String(reason));
    }
    return null;
  }, [projectId]);

  useEffect(() => {
    void reload();
    return () => { generation.current += 1; };
  }, [reload]);
  // A different project starts from a blank page rather than the last one's values.
  useEffect(() => { setView(null); }, [projectId]);

  const sending = useRef<Promise<unknown>>(Promise.resolve());
  const save = async (key: string, value: unknown, scope: SettingScope) => {
    const request = ++generation.current;
    // One after the other: each answer describes all the settings, and the last has to know of the ones before it.
    const sent = sending.current.then(() => api.setRuntimeSetting(projectId, { scope, key, value }));
    sending.current = sent.catch(() => undefined);
    const next = await run(() => sent);
    const savedView = asView(next);
    if (!savedView) return false;
    if (request === generation.current) {
      setView(savedView);
      onSaved?.(savedView);
    }
    return true;
  };

  const item = (key: string) => view?.settings.find((entry) => entry.key === key);
  return { view, error, save, reload, item };
}

/** Text shown for a value in an input or a hint. */
export function display(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return value.join(", ");
  return String(value);
}

export function fileValue(item: RuntimeSetting, scope: SettingScope): unknown {
  return scope === "user" ? item.user_value : item.project_value;
}

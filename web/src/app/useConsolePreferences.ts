import { useState } from "react";
import { api } from "../api";
import { browserLocale, setLocale } from "../i18n";
import type { ExecutionMode, RuntimeSettingsView } from "../types";
import type { PreferencePatch } from "../components/panels/settings/entries";
import { defaultInspectorWidth, parseInspectorWidth } from "../components/inspector/inspectorWidth";
import type { AppearancePreferences, useAppearance } from "./useAppearance";
import type { LayoutPreferences, useWorkspaceLayout } from "./useWorkspaceLayout";

export type Preferences = AppearancePreferences & LayoutPreferences & {
  interface_language: string;
  interface_language_saved?: boolean;
};

/**
 * Saved preferences (language, look, panel layout) and runtime settings, and
 * how changes to them reach the rest of the console.
 */
export function useConsolePreferences({ appearance, layout, onDefaultExecution, onDefaultPermission }: {
  appearance: ReturnType<typeof useAppearance>;
  layout: ReturnType<typeof useWorkspaceLayout>;
  onDefaultExecution: (mode: ExecutionMode) => void;
  onDefaultPermission: (mode: string) => void;
}) {
  const [settingsView, setSettingsView] = useState<RuntimeSettingsView | null>(null);

  const applyPreferences = (prefs: Preferences) => {
    // Until a choice is saved, follow the browser's language and color scheme.
    setLocale(prefs.interface_language_saved === false ? browserLocale() : prefs.interface_language);
    appearance.applyPreferences(prefs);
    layout.applyPreferences(prefs);
  };

  const runtimeSaved = (view: RuntimeSettingsView) => {
    setSettingsView(view);
    const mode = view.settings.find((item) => item.key === "sandbox.default_execution")?.value;
    if (mode === "sandbox" || mode === "host") onDefaultExecution(mode);
  };

  /** Reloads everything after settings were imported or reset. */
  const refreshConfiguration = (projectId: string | null) => {
    api.preferences().then(applyPreferences).catch(() => undefined);
    api.runtimeSettings(projectId).then(runtimeSaved).catch(() => undefined);
    api.permissionDefaults(projectId).then(({ mode }) => onDefaultPermission(mode)).catch(() => undefined);
  };

  const savePreference = async (patch: PreferencePatch & { inspector_width?: number }) => {
    const saved = await api.setPreference(patch);
    if (patch.thought_style) appearance.applyThoughtStyle(saved.thought_style ?? patch.thought_style);
    if (patch.turn_steps) appearance.applyTurnSteps(saved.turn_steps ?? patch.turn_steps);
    if (patch.theme) appearance.chooseTheme(patch.theme, saved.theme);
    if (patch.inspector_open !== undefined) layout.setInspectorOpen(saved.inspector_open);
    if (patch.interface_language) setLocale(saved.interface_language);
    if (patch.inspector_width !== undefined) {
      layout.setInspectorWidth(parseInspectorWidth(saved.inspector_width) ?? defaultInspectorWidth());
    }
  };

  return { settingsView, setSettingsView, applyPreferences, runtimeSaved, refreshConfiguration, savePreference };
}

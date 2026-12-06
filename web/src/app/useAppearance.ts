import { useCallback, useEffect, useRef, useState } from "react";
import { paintTheme, paintedTheme, systemTheme, type Theme } from "../theme";
import { paintThoughtStyle, paintedThoughtStyle, type ThoughtStyle } from "../thoughtStyle";
import { paintTurnSteps, paintedTurnSteps, type TurnSteps } from "../turnSteps";

export type ThemeChoice = "system" | Theme;

/** The parts of the saved preferences that decide how the console looks. */
export type AppearancePreferences = {
  theme: Theme;
  theme_saved?: boolean;
  thought_style?: ThoughtStyle;
  turn_steps?: TurnSteps;
};

/**
 * Theme, reasoning style and whether finished turns fold their work. Until a theme is saved the console follows the
 * system color scheme, including changes made while it is open.
 */
export function useAppearance() {
  const [themeChoice, setThemeChoice] = useState<ThemeChoice>("system");
  const [theme, setTheme] = useState<Theme>(paintedTheme);
  const [thoughtStyle, setThoughtStyle] = useState<ThoughtStyle>(paintedThoughtStyle);
  const [turnSteps, setTurnSteps] = useState<TurnSteps>(paintedTurnSteps);
  const followsSystem = useRef(false);

  const applyTheme = useCallback((next: Theme) => {
    setTheme(next);
    paintTheme(next);
  }, []);

  useEffect(() => {
    const media = window.matchMedia?.("(prefers-color-scheme: light)");
    if (!media) return;
    const changed = () => { if (followsSystem.current) applyTheme(systemTheme()); };
    media.addEventListener?.("change", changed);
    return () => media.removeEventListener?.("change", changed);
  }, [applyTheme]);

  const applyThoughtStyle = useCallback((next: ThoughtStyle) => {
    setThoughtStyle(next);
    paintThoughtStyle(next);
  }, []);

  const applyTurnSteps = useCallback((next: TurnSteps) => {
    setTurnSteps(next);
    paintTurnSteps(next);
  }, []);

  /** `saved` is the theme the server stored; "system" means follow the color scheme. */
  const chooseTheme = useCallback((choice: ThemeChoice, saved: Theme) => {
    followsSystem.current = choice === "system";
    setThemeChoice(followsSystem.current ? "system" : saved);
    applyTheme(followsSystem.current ? systemTheme() : saved);
  }, [applyTheme]);

  const applyPreferences = useCallback((prefs: AppearancePreferences) => {
    chooseTheme(prefs.theme_saved === false ? "system" : prefs.theme, prefs.theme);
    applyThoughtStyle(prefs.thought_style ?? "quiet");
    applyTurnSteps(prefs.turn_steps ?? "fold");
  }, [chooseTheme, applyThoughtStyle, applyTurnSteps]);

  return {
    theme, themeChoice, thoughtStyle, turnSteps, chooseTheme, applyThoughtStyle, applyTurnSteps, applyPreferences,
  };
}

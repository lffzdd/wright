/** A finished turn's work before its answer: folded into one line, or left expanded. */
export type TurnSteps = "fold" | "expand";

const CACHE_KEY = "wright.turn_steps";

export function isTurnSteps(value: unknown): value is TurnSteps {
  return value === "fold" || value === "expand";
}

/** The choice painted last time, so a reload does not flash folded turns open, or the reverse. */
export function cachedTurnSteps(): TurnSteps | null {
  try {
    const value = window.localStorage.getItem(CACHE_KEY);
    return isTurnSteps(value) ? value : null;
  } catch {
    return null;
  }
}

/** The timeline reads it from `data-turn-steps` on the root: folded rows stay in the page, so CSS shows them. */
export function paintTurnSteps(next: TurnSteps): void {
  document.documentElement.dataset.turnSteps = next;
  try {
    window.localStorage.setItem(CACHE_KEY, next);
  } catch {
    // Storage can be blocked; painting still worked.
  }
}

export function paintedTurnSteps(): TurnSteps {
  const value = document.documentElement.dataset.turnSteps;
  return isTurnSteps(value) ? value : "fold";
}

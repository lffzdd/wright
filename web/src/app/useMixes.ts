import { useState } from "react";

/** The blocks of one conversation and the presets it can call on, as they differ from those of its preset.
 * Nothing of it is saved as a preset. */
export type Mix = { work: string; blocks: string[]; added: string[]; removed: string[] };

// Those kept under the name before this one do not say whether they have the instructions.
const KEY = "wright:recent-mixes-2";
const KEPT = 3;
const WORDS = ["blocks", "added", "removed"] as const;

const isMix = (value: Mix): boolean => typeof value?.work === "string"
  && WORDS.every((key) => Array.isArray(value[key]) && value[key].every((id) => typeof id === "string"));

function stored(): Mix[] {
  try {
    const found = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(found) ? found.filter(isMix).slice(0, KEPT) : [];
  } catch { return []; }
}

const same = (one: Mix, other: Mix) => one.work === other.work
  && [...one.blocks].sort().join() === [...other.blocks].sort().join();

/** Null where these are the blocks of the preset. `unusable` ones are not counted as changes. */
export function mixOf(work: string, base: string[], blocks: string[], unusable: string[] = []): Mix | null {
  const counts = (id: string) => !unusable.includes(id);
  const added = blocks.filter((id) => !base.includes(id) && counts(id));
  const removed = base.filter((id) => !blocks.includes(id) && counts(id));
  return added.length + removed.length ? { work, blocks, added, removed } : null;
}

/** What was put together for the next conversation only, and the last ones that were used. */
export function useMixes() {
  const [mix, choose] = useState<Mix | null>(null);
  const [recent, setRecent] = useState(stored);
  return {
    mix, choose, recent,
    /** A conversation began with it. The next one starts from its preset again. */
    used: () => {
      if (!mix) return;
      const next = [mix, ...recent.filter((item) => !same(item, mix))].slice(0, KEPT);
      setRecent(next);
      choose(null);
      try { localStorage.setItem(KEY, JSON.stringify(next)); } catch { /* storage unavailable */ }
    },
  };
}

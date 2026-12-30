import type { IconName } from "../../ui/Icon";
import type { ReactNode } from "react";
import type { useT } from "../../../i18n";
import type { McpServerView, RuntimeSetting } from "../../../types";
import type { ThoughtStyle } from "../../../thoughtStyle";
import type { TurnSteps } from "../../../turnSteps";
import { SettingRow, type FieldContext } from "./fields";
import type { WorksHost } from "../../works/WorksSection";
import type { BlocksState } from "./blocks/useBlocks";
import type { HooksState, McpConfigState, PermissionDefaultsState, PluginsState, SecretsState, SkillSwitchesState } from "./resources";
import type { Run, RuntimeSettingsState } from "./useRuntimeSettings";

export const SECTION_ICONS = {
  general: "sliders", appearance: "brush", models: "cpu", blocks: "brick", works: "box", permissions: "shield", tools: "terminal",
  mcp: "plug", plugins: "puzzle", shortcuts: "keyboard", usage: "card",
  context: "gauge", memory: "sparkle", knowledge: "book", advanced: "wrench", about: "info",
} as const satisfies Record<string, IconName>;
export type SectionId = keyof typeof SECTION_ICONS;
export const SECTION_GROUPS: ReadonlyArray<{ id: string; sections: readonly SectionId[] }> = [
  { id: "preferences", sections: ["general", "appearance", "shortcuts"] },
  { id: "models_capabilities", sections: ["models", "blocks", "works", "context", "tools", "mcp", "plugins", "memory", "knowledge"] },
  { id: "safety", sections: ["permissions"] },
  { id: "system", sections: ["usage", "advanced", "about"] },
];
export const SECTIONS: SectionId[] = SECTION_GROUPS.flatMap((group) => [...group.sections]);

/**
 * One row of the page. ``group`` names the card it sits in; entries of one
 * group in a row share a card with that heading.
 */
export type Entry = { id: string; terms: string; node: ReactNode; group?: string };

/** The parts of the Models section. */
export const MODELS_TABS = ["roles", "providers", "options"] as const;
export type ModelsTab = typeof MODELS_TABS[number];

export type PreferencePatch = {
  theme?: "dark" | "light" | "system"; inspector_open?: boolean; interface_language?: string; thought_style?: ThoughtStyle;
  turn_steps?: TurnSteps;
};

export type SectionContext = {
  tr: ReturnType<typeof useT>;
  projectId: string | null;
  configurationApplied: () => void;
  openSession?: (id: string) => void;
  onOpenSkills?: () => void;
  openSection: (section: SectionId, tab?: ModelsTab) => void;
  modelsTab: ModelsTab;
  searching: boolean;
  runtime: RuntimeSettingsState;
  /** Runs one write and reports it in the page header. */
  run: Run;
  field: FieldContext;
  secrets: SecretsState;
  permissions: PermissionDefaultsState;
  skills: SkillSwitchesState;
  mcp: McpConfigState;
  plugins: PluginsState;
  blocks: BlocksState;
  works?: WorksHost;
  liveMcp?: { id: string; servers: McpServerView[] };
  hooks: HooksState;
  /** Appearance preferences live in preferences.json, not in settings. */
  appearance: {
    theme: "dark" | "light" | "system"; thoughtStyle: ThoughtStyle; turnSteps: TurnSteps; inspectorOpen: boolean;
    apply: (patch: PreferencePatch) => void;
  };
  showKeys: boolean;
  setShowKeys: (value: boolean) => void;
  /** A row for a typed setting, or null when the server does not know the key. */
  row: (key: string, extra?: Omit<Parameters<typeof SettingRow>[0], "item" | "ctx">, group?: string) => Entry | null;
};

/** Search text for one key: its label, hint, dotted name and variables. */
export function settingTerms(tr: ReturnType<typeof useT>, item: RuntimeSetting): string {
  const hintKey = `web.setting.${item.key}.hint`;
  return [tr(`web.setting.${item.key}`), tr(hintKey) === hintKey ? item.description : tr(hintKey), item.key, ...item.env].join(" ");
}

export function present(list: Array<Entry | null | false | undefined>): Entry[] {
  return list.filter((entry): entry is Entry => Boolean(entry));
}

/** A row that only explains, such as why the options below are hidden. */
export function note(id: string, text: string, group?: string): Entry {
  return { id, terms: "", group, node: <p className="hint settings-gated">{text}</p> };
}

/** Consecutive entries of one group, so each becomes one card. */
export function grouped(entries: Entry[]): Array<{ group: string; items: Entry[] }> {
  const groups: Array<{ group: string; items: Entry[] }> = [];
  for (const entry of entries) {
    const name = entry.group ?? "";
    const last = groups[groups.length - 1];
    if (last && last.group === name) last.items.push(entry);
    else groups.push({ group: name, items: [entry] });
  }
  return groups;
}

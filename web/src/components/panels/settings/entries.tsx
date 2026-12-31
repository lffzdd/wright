import type { IconName } from "../../ui/Icon";
import type { ReactNode } from "react";
import type { useT } from "../../../i18n";
import type { RuntimeSetting } from "../../../types";
import type { ThoughtStyle } from "../../../thoughtStyle";
import type { TurnSteps } from "../../../turnSteps";
import { SettingRow, type FieldContext } from "./fields";
import type { WorksHost } from "../../works/worksEntries";
import type { BlocksState } from "./blocks/useBlocks";
import type { HooksState, McpConfigState, PermissionDefaultsState, PluginsState, SecretsState, SkillSwitchesState } from "./resources";
import type { Run, RuntimeSettingsState } from "./useRuntimeSettings";

/** The parts of the settings: each is a page, or a tab of one. */
export const SECTIONS = [
  "general", "shortcuts", "appearance", "models", "providers", "context", "permissions", "memory", "knowledge", "usage", "advanced", "about",
] as const;
export type SectionId = typeof SECTIONS[number];

/** The tabs of the page of the tools, which stands beside the conversations. */
export const TOOL_TABS = ["tools", "mcp", "skills", "plugins"] as const;
export type ToolsTab = typeof TOOL_TABS[number];
/** Where something is set: in the settings, or among the tools. */
export type Place = SectionId | ToolsTab;
export const isToolsTab = (place: Place): place is ToolsTab => (TOOL_TABS as readonly Place[]).includes(place);

type Page = { icon: IconName; parts: readonly [SectionId, ...SectionId[]] };

/** In the order of the list. A page has tabs where it holds more than one kind of thing; its first part names it. */
export const PAGE_GROUPS: ReadonlyArray<{ id: string; pages: readonly Page[] }> = [
  { id: "preferences", pages: [
    { icon: "sliders", parts: ["general", "shortcuts"] },
    { icon: "brush", parts: ["appearance"] },
  ] },
  { id: "agent", pages: [
    { icon: "cpu", parts: ["models", "providers", "context"] },
    { icon: "shield", parts: ["permissions"] },
    { icon: "brain", parts: ["memory"] },
    { icon: "book", parts: ["knowledge"] },
  ] },
  { id: "system", pages: [
    { icon: "card", parts: ["usage"] },
    { icon: "wrench", parts: ["advanced"] },
    { icon: "info", parts: ["about"] },
  ] },
];
export const PAGES = PAGE_GROUPS.flatMap(({ pages }) => pages);
export type SettingsPageOf = Page;
export const pageOf = (section: SectionId) => PAGES.find(({ parts }) => parts.includes(section)) ?? PAGES[0];

/**
 * One row of the page. ``group`` names the card it sits in; entries of one
 * group in a row share a card with that heading.
 */
export type Entry = { id: string; terms: string; node: ReactNode; group?: string };

export type PreferencePatch = {
  theme?: "dark" | "light" | "system"; inspector_open?: boolean; interface_language?: string; thought_style?: ThoughtStyle;
  turn_steps?: TurnSteps;
};

export type SectionContext = {
  tr: ReturnType<typeof useT>;
  projectId: string | null;
  configurationApplied: () => void;
  openSession?: (id: string) => void;
  /** ``group`` is a group of tools to unfold there. */
  openSection: (section: Place, group?: string) => void;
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

/** Makes the rows for typed settings; keyed by project so each picks its file again when the project changes. */
export function settingRows(
  { tr, projectId, runtime, field }: Pick<SectionContext, "tr" | "projectId" | "runtime" | "field">,
): SectionContext["row"] {
  return (key, extra = {}, group) => {
    const item = runtime.item(key);
    if (!item) return null;
    return { id: key, group, terms: settingTerms(tr, item),
      node: <SettingRow key={projectId ?? ""} item={item} ctx={field} {...extra} /> };
  };
}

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

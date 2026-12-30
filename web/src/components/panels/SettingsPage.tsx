import { Icon } from "../ui/Icon";
import { useEffect, useRef, useState } from "react";
import { useT } from "../../i18n";
import type { RuntimeSetting, RuntimeSettingsView } from "../../types";
import type { ThoughtStyle } from "../../thoughtStyle";
import type { TurnSteps } from "../../turnSteps";
import { Tabs } from "./capability";
import {
  grouped, SECTION_GROUPS, SECTION_ICONS, SECTIONS, settingTerms,
  MODELS_TABS, type Entry, type ModelsTab, type PreferencePatch, type SectionContext, type SectionId,
} from "./settings/entries";
import { SettingRow, useSettingText } from "./settings/fields";
import { contextEntries, modelsEntries } from "./settings/ModelsSection";
import {
  advancedEntries, appearanceEntries, generalEntries, knowledgeEntries, memoryEntries, sectionHelp, sectionSwitch,
} from "./settings/OtherSections";
import { permissionsEntries } from "./settings/PermissionsSection";
import {
  useHooks, useMcpConfig, usePermissionDefaults, usePlugins, useReloadOnChange, useSecrets, useSkillSwitches,
} from "./settings/resources";
import { BlockSets, blocksEntries } from "./settings/blocks/BlocksSection";
import { WorksControl, worksEntries, type WorksHost } from "../works/WorksSection";
import { useBlocks } from "./settings/blocks/useBlocks";
import { pluginEntries } from "./settings/PluginsCard";
import { mcpEntries, toolsEntries } from "./settings/ToolsSection";
import { useProvidersFirst, useRuntimeSettings, useSaveStatus } from "./settings/useRuntimeSettings";
import { usageEntries, aboutEntries } from "./settings/ManagementSections";
import { shortcutEntries } from "./settings/ShortcutSection";
import { SettingsFrame } from "./settings/SettingsFrame";

const BUILDERS: Record<SectionId, (ctx: SectionContext) => Entry[]> = {
  general: generalEntries,
  appearance: appearanceEntries,
  models: modelsEntries,
  blocks: blocksEntries,
  works: worksEntries,
  context: contextEntries,
  permissions: permissionsEntries,
  tools: toolsEntries,
  mcp: mcpEntries,
  plugins: pluginEntries,
  shortcuts: shortcutEntries,
  usage: usageEntries,
  about: aboutEntries,
  memory: memoryEntries,
  knowledge: knowledgeEntries,
  advanced: advancedEntries,
};

/** Sections whose rows need the typed settings to have loaded. */
const NEEDS_SETTINGS = new Set<SectionId>(["models", "context", "memory", "knowledge"]);

const SHOW_KEYS = "wright.settings.showKeys";
function readShowKeys(): boolean {
  try { return localStorage.getItem(SHOW_KEYS) === "1"; } catch { return false; }
}
function writeShowKeys(value: boolean) {
  try { localStorage.setItem(SHOW_KEYS, value ? "1" : "0"); } catch { /* per-viewer convenience only */ }
}

export function SettingsPage({
  theme, thoughtStyle = "quiet", turnSteps = "fold", inspectorOpen, save, projectId = null,
  section: requestedSection, onSection, onClose, openSession, onOpenSkills, onRuntimeSaved, onPermissionDefault,
  onConfigurationApplied, liveMcp, works, shown = true,
}: {
  theme: "dark" | "light" | "system";
  thoughtStyle?: ThoughtStyle;
  turnSteps?: TurnSteps;
  inspectorOpen: boolean;
  projectId?: string | null;
  save: (patch: PreferencePatch) => Promise<void>;
  section?: SectionId;
  onSection?: (section: SectionId) => void;
  onClose?: () => void;
  openSession?: (id: string) => void;
  onOpenSkills?: () => void;
  liveMcp?: SectionContext["liveMcp"];
  works?: WorksHost;
  shown?: boolean;
  onPermissionDefault?: (mode: string) => void;
  onRuntimeSaved?: (view: RuntimeSettingsView) => void;
  onConfigurationApplied?: () => void;
}) {
  const tr = useT();
  const status = useSaveStatus();
  const runtime = useRuntimeSettings(projectId, status.run, onRuntimeSaved);
  const providersFirst = useProvidersFirst(runtime.view, shown);
  const secrets = useSecrets(status.run);
  const permissions = usePermissionDefaults(projectId, status.run, onPermissionDefault);
  const skills = useSkillSwitches(projectId, status.run);
  const mcp = useMcpConfig(projectId, status.run);
  const plugins = usePlugins(status.run);
  const blocks = useBlocks(projectId, status.run, () => { void runtime.reload(); });
  const hooks = useHooks(projectId, String(runtime.item("hooks.config")?.value ?? ""), status.run);
  useReloadOnChange(weighsOnBlocks(runtime.view), blocks.reload);
  useReloadOnChange(runtime.item("mcp.trust_project")?.value, mcp.reload);
  useReloadOnChange(runtime.item("hooks.trust_project")?.value, hooks.project.reload);
  const [localSection, setSection] = useState<SectionId>("general");
  const section = requestedSection ?? localSection;
  const body = useRef<HTMLDivElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (body.current) body.current.scrollTop = 0;
  }, [section]);
  const [query, setQuery] = useState("");
  const [chosenTab, setModelsTab] = useState<ModelsTab>();
  const modelsTab = chosenTab ?? (providersFirst ? "providers" : "roles");
  const [showKeys, setShowKeysState] = useState(readShowKeys);

  const needle = query.trim().toLowerCase();
  const field = { save: runtime.save, showKeys, hasProject: Boolean(projectId) };
  const ctx: SectionContext = {
    tr, projectId, searching: Boolean(needle), modelsTab, runtime, run: status.run, field,
    secrets, permissions, skills, mcp, plugins, blocks, works, hooks, showKeys, liveMcp, openSession, onOpenSkills,
    openSection: (id, tab) => {
      if (tab) setModelsTab(tab);
      go(id);
    },
    configurationApplied: () => {
      runtime.reload();
      permissions.reload();
      mcp.reload();
      hooks.reload();
      onConfigurationApplied?.();
    },
    setShowKeys: (value) => { setShowKeysState(value); writeShowKeys(value); },
    appearance: {
      theme, thoughtStyle, turnSteps, inspectorOpen,
      apply: (patch) => { status.run(() => save(patch)).catch(() => undefined); },
    },
    row: (key, extra = {}, group) => {
      const item = runtime.item(key);
      if (!item) return null;
      // Keyed by project so each row picks its file again when the project changes.
      return { id: key, group, terms: settingTerms(tr, item), node: <SettingRow key={projectId ?? ""} item={item} ctx={field} {...extra} /> };
    },
  };

  const sectionsShown: SectionId[] = needle ? SECTIONS : [section];
  const visible = sectionsShown
    .map((id) => ({ id, items: sectionItems(id, ctx, needle) }))
    .filter((group) => !needle || group.items.length);

  const go = (id: SectionId) => {
    setQuery("");
    setSection(id);
    onSection?.(id);
    if (body.current) body.current.scrollTop = 0;
  };
  const search = <label className="settings-search set-search">
    <Icon name="search" size={14} />
    <input ref={searchInput} type="search" aria-label={tr("web.settings.search")} placeholder={tr("web.settings.search")}
      value={query} onChange={(event) => {
        setQuery(event.target.value);
        if (body.current) body.current.scrollTop = 0;
      }} />
    {query && <button type="button" className="set-search-clear" aria-label={tr("web.settings.search_clear")}
      onClick={() => { setQuery(""); searchInput.current?.focus({ preventScroll: true }); }}>
      <Icon name="x" size={12} />
    </button>}
  </label>;
  const total = visible.reduce((count, group) => count + group.items.length, 0);
  const title = needle ? tr("web.settings.result_count", { count: total }) : tr(`web.settings.section.${section}`);
  const escape = () => {
    if (query) {
      setQuery("");
      searchInput.current?.focus({ preventScroll: true });
      return;
    }
    onClose?.();
  };
  return <SettingsFrame
    shown={shown} section={section} title={title} notice={status.notice} search={search} searching={Boolean(needle)}
    control={needle ? undefined : sectionControl(ctx, section)}
    help={needle ? undefined : sectionHelp(section, tr)}
    onEscape={escape} onClose={onClose}
    navigation={<div className="set-tabs" role="tablist" aria-orientation="vertical" onKeyDown={(event) => {
      const direction = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[event.key];
      if (!direction) return;
      const tabs = Array.from(event.currentTarget.querySelectorAll("button"));
      const active = tabs.indexOf(event.target as HTMLButtonElement);
      if (active < 0) return;
      event.preventDefault();
      const next = (active + direction + tabs.length) % tabs.length;
      go(SECTIONS[next]);
      tabs[next].focus();
    }}>
      {SECTION_GROUPS.map((group) => <div key={group.id} className="set-nav-group-block" role="presentation">
        <div className="set-nav-group" role="presentation">{tr(`web.settings.nav.${group.id}`)}</div>
        {group.sections.map((id) => {
          const count = visible.find((entry) => entry.id === id)?.items.length;
          return <button key={id} type="button" role="tab" id={`settings-tab-${id}`} aria-controls={`settings-section-${id}`}
            aria-selected={section === id} tabIndex={section === id ? 0 : -1} onClick={() => go(id)}
            className={`set-tab${section === id ? " on" : ""}${needle && !count ? " nomatch" : ""}`}>
            <Icon name={SECTION_ICONS[id]} size={15} /><span>{tr(`web.settings.section.${id}`)}</span>
            {needle && Boolean(count) && <span className="cnt">{count}</span>}
          </button>;
        })}
      </div>)}
    </div>}
  >
    <div ref={body} className="settings-content set-body">
      <StatusBar loadError={runtime.error} warnings={runtime.view?.warnings ?? []}
        locked={lockedSettings(runtime.view?.settings, visible.flatMap((group) => group.items))} />
      {visible.length === 0 && <div className="settings-no-match set-empty">
        <Icon name="search" size={28} strokeWidth={1.4} />
        <b>{query ? tr("web.settings.no_match", { query }) : tr("web.settings.empty_title")}</b>
        <p>{tr("web.settings.empty_hint")}</p>
      </div>}
      {visible.map((group) => <section key={group.id} className="settings-section pane" role="tabpanel"
        id={`settings-section-${group.id}`} aria-labelledby={`settings-tab-${group.id}`}>
        <h2 className="pane-title"><Icon name={SECTION_ICONS[group.id]} size={14} />{tr(`web.settings.section.${group.id}`)}</h2>
        {group.id === "models" && !needle && <Tabs label={tr("web.settings.section.models")} value={modelsTab} onChange={setModelsTab}
          tabs={MODELS_TABS.map((value) => ({ value, label: tr(`web.models.tab.${value}`) }))} />}
        {grouped(group.items).map((card) =>
          <SettingsCard key={`${card.group}-${card.items[0].id}`} group={card.group} items={card.items} />)}
      </section>)}
    </div>
  </SettingsFrame>;
}

/** What stands beside the title of a section. */
function sectionControl(ctx: SectionContext, section: SectionId) {
  if (section === "blocks") return <BlockSets blocks={ctx.blocks} hasProject={Boolean(ctx.projectId)} />;
  if (section === "works") return ctx.works && <WorksControl {...ctx.works} />;
  return section === "memory" || section === "knowledge" ? sectionSwitch(ctx, section) : undefined;
}

/** The settings that change which blocks are on, or what they cost. */
function weighsOnBlocks(view: RuntimeSettingsView | null): string | undefined {
  const keys = ["memory.enabled", "knowledge.enabled", "images.model", "tools.disabled", "tools.web_search"];
  if (!view) return undefined;
  return JSON.stringify(view.settings.filter(({ key }) => keys.includes(key)).map(({ value }) => value));
}

function sectionItems(id: SectionId, ctx: SectionContext, needle: string): Entry[] {
  if (NEEDS_SETTINGS.has(id) && !ctx.runtime.view) {
    return needle ? [] : [{ id: "loading", terms: "", node: <p className="hint settings-gated">{ctx.runtime.error ? "" : ctx.tr("web.panel.loading")}</p> }];
  }
  const items = BUILDERS[id](ctx);
  return needle ? items.filter((entry) => entry.terms.toLowerCase().includes(needle)) : items;
}

function SettingsCard({ group, items }: { group: string; items: Entry[] }) {
  const tr = useT();
  const hintKey = `web.settings.group.${group}.hint`;
  const hint = tr(hintKey);
  return <div className="settings-card-group set-sec">
    {group && <div className="settings-group-head">
      <h3 className="set-sec-h">{tr(`web.settings.group.${group}`)}</h3>
      {hint && hint !== hintKey && <p className="hint">{hint}</p>}
    </div>}
    <div className="settings-panel">
      {items.map((entry) => <div key={entry.id} className="settings-entry">{entry.node}</div>)}
    </div>
  </div>;
}

/** The locked ones among the rows on screen. */
function lockedSettings(settings: RuntimeSetting[] | undefined, shown: Entry[]): RuntimeSetting[] {
  const ids = new Set(shown.map((entry) => entry.id));
  return (settings ?? []).filter((item) => item.env_override && ids.has(item.key));
}

/** Save state, load errors, and which keys the environment decides. */
function StatusBar({ loadError, warnings, locked }: {
  loadError: string; warnings: string[]; locked: RuntimeSetting[];
}) {
  const tr = useT();
  return <div className="settings-status-bar">
    {loadError && <p className="settings-problem" role="alert">{loadError}</p>}
    {warnings.map((warning) => <p key={warning} className="settings-problem">{warning}</p>)}
    {locked.length > 0 && <details className="settings-locked">
      <summary><Icon name="key" size={13} />{tr("web.settings.locked_count", { count: locked.length })}</summary>
      <ul>{locked.map((item) => <LockedItem key={item.key} item={item} />)}</ul>
      <p className="hint">{tr("web.settings.locked_hint")}</p>
    </details>}
  </div>;
}

function LockedItem({ item }: { item: RuntimeSetting }) {
  const { label } = useSettingText(item);
  return <li><span>{label}</span><code>{item.env_set ?? item.env.join(" / ")}</code></li>;
}

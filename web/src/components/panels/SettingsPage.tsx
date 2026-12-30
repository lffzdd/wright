import { Icon } from "../ui/Icon";
import { useEffect, useRef, useState } from "react";
import { useT } from "../../i18n";
import type { RuntimeSetting, RuntimeSettingsView } from "../../types";
import type { ThoughtStyle } from "../../thoughtStyle";
import type { TurnSteps } from "../../turnSteps";
import { Tabs } from "./capability";
import {
  grouped, PAGE_GROUPS, pageOf, PAGES, SECTIONS, settingTerms,
  type Entry, type PreferencePatch, type SectionContext, type SectionId, type SettingsPageOf,
} from "./settings/entries";
import { RowTip, SettingRow, useSettingText } from "./settings/fields";
import { assignmentEntries, contextEntries, providerEntries } from "./settings/ModelsSection";
import {
  advancedEntries, appearanceEntries, generalEntries, knowledgeEntries, memoryEntries, sectionHelp, sectionSwitch,
} from "./settings/OtherSections";
import { permissionsEntries } from "./settings/PermissionsSection";
import {
  useHooks, useMcpConfig, usePermissionDefaults, usePlugins, useReloadOnChange, useSecrets, useSkillSwitches,
} from "./settings/resources";
import { worksEntries, type WorksHost } from "../works/worksEntries";
import { useBlocks } from "./settings/blocks/useBlocks";
import { pluginEntries } from "./settings/PluginsCard";
import type { SavedServer } from "./settings/McpForm";
import { mcpEntries, skillsEntries, toolsEntries } from "./settings/ToolsSection";
import { useProvidersFirst, useRuntimeSettings, useSaveStatus } from "./settings/useRuntimeSettings";
import { usageEntries, aboutEntries } from "./settings/ManagementSections";
import { shortcutEntries } from "./settings/ShortcutSection";
import { SettingsFrame } from "./settings/SettingsFrame";

/** Found by a search only, and changed on a page of their own beside the conversations. */
type Found = SectionId | "works";

const BUILDERS: Record<Found, (ctx: SectionContext) => Entry[]> = {
  general: generalEntries,
  shortcuts: shortcutEntries,
  appearance: appearanceEntries,
  models: assignmentEntries,
  providers: providerEntries,
  context: contextEntries,
  tools: toolsEntries,
  mcp: mcpEntries,
  skills: skillsEntries,
  plugins: pluginEntries,
  permissions: permissionsEntries,
  memory: memoryEntries,
  knowledge: knowledgeEntries,
  usage: usageEntries,
  advanced: advancedEntries,
  about: aboutEntries,
  works: worksEntries,
};

/** Sections whose rows need the typed settings to have loaded. */
const NEEDS_SETTINGS = new Set<Found>(["models", "providers", "context", "memory", "knowledge"]);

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
  /** The tab each page was left on. */
  const [tabs, setTabs] = useState<Partial<Record<SectionId, SectionId>>>({});
  const asked = requestedSection ?? localSection;
  // Without a provider there is nothing to assign yet.
  const section = asked === "models" && providersFirst && !tabs.models ? "providers" : asked;
  const page = pageOf(section);
  const body = useRef<HTMLDivElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (body.current) body.current.scrollTop = 0;
  }, [section]);
  const [query, setQuery] = useState("");
  const [addedMcp, setAddedMcp] = useState<SavedServer>();
  const [showKeys, setShowKeysState] = useState(readShowKeys);

  const needle = query.trim().toLowerCase();
  const field = { save: runtime.save, showKeys, hasProject: Boolean(projectId) };
  const ctx: SectionContext = {
    tr, projectId, searching: Boolean(needle), runtime, run: status.run, field,
    secrets, permissions, skills, mcp, plugins, blocks, works, hooks, showKeys, liveMcp, openSession, onOpenSkills,
    openSection: (id) => go(id), addedMcp,
    onMcpAdded: (server) => { go("mcp"); setAddedMcp(server); },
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

  const sectionsShown: readonly Found[] = needle ? [...SECTIONS, "works"] : [section];
  const visible = sectionsShown
    .map((id) => ({ id, items: sectionItems(id, ctx, needle) }))
    .filter((group) => !needle || group.items.length);

  const go = (id: SectionId) => {
    setQuery("");
    setAddedMcp(undefined);
    setSection(id);
    onSection?.(id);
    if (body.current) body.current.scrollTop = 0;
  };
  const openTab = (id: SectionId) => { setTabs({ ...tabs, [page.parts[0]]: id }); go(id); };
  const openPage = ({ parts: [first] }: SettingsPageOf) => go(tabs[first] ?? first);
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
  const title = needle ? tr("web.settings.result_count", { count: total }) : pageName(page, tr);
  const escape = () => {
    if (query) {
      setQuery("");
      searchInput.current?.focus({ preventScroll: true });
      return;
    }
    onClose?.();
  };
  return <SettingsFrame
    shown={shown} section={page.parts[0]} title={title} notice={status.notice}
    search={search} searching={Boolean(needle)}
    help={needle || page.parts.length > 1 ? undefined : sectionHelp(section, tr)}
    onEscape={escape} onClose={onClose}
    navigation={<div className="set-tabs" role="tablist" aria-orientation="vertical" onKeyDown={(event) => {
      const direction = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[event.key];
      if (!direction) return;
      const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>("button"));
      const active = buttons.indexOf(event.target as HTMLButtonElement);
      if (active < 0) return;
      event.preventDefault();
      const next = (active + direction + buttons.length) % buttons.length;
      openPage(PAGES[next]);
      buttons[next].focus();
    }}>
      {PAGE_GROUPS.map((group) => <div key={group.id} className="set-nav-group-block" role="presentation">
        <div className="set-nav-group" role="presentation">{tr(`web.settings.nav.${group.id}`)}</div>
        {group.pages.map((item) => {
          const [id] = item.parts;
          const count = visible.filter((entry) => (item.parts as readonly Found[]).includes(entry.id))
            .reduce((sum, { items }) => sum + items.length, 0);
          const on = item === page;
          return <button key={id} type="button" role="tab" id={`settings-tab-${id}`} aria-selected={on}
            aria-controls={on ? `settings-section-${section}` : undefined}
            tabIndex={on ? 0 : -1} onClick={() => openPage(item)}
            className={`set-tab${on ? " on" : ""}${needle && !count ? " nomatch" : ""}`}>
            <Icon name={item.icon} size={15} /><span>{pageName(item, tr)}</span>
            {needle && count > 0 && <span className="cnt">{count}</span>}
          </button>;
        })}
      </div>)}
    </div>}
  >
    <div ref={body} className="settings-content set-body">
      {!needle && page.parts.length > 1 && <div className="set-part-tabs">
        <Tabs label={pageName(page, tr)} value={section} onChange={openTab}
          tabs={page.parts.map((value) => ({ value, label: tr(`web.settings.tab.${value}`) }))} />
        {sectionHelp(section, tr)}
        {(section === "memory" || section === "knowledge") && <div className="set-part-control">{sectionSwitch(ctx, section)}</div>}
      </div>}
      <StatusBar loadError={runtime.error} warnings={runtime.view?.warnings ?? []}
        locked={lockedSettings(runtime.view?.settings, visible.flatMap((group) => group.items))} />
      {visible.length === 0 && <div className="settings-no-match set-empty">
        <Icon name="search" size={28} strokeWidth={1.4} />
        <b>{query ? tr("web.settings.no_match", { query }) : tr("web.settings.empty_title")}</b>
        <p>{tr("web.settings.empty_hint")}</p>
      </div>}
      {visible.map((group) => <section key={group.id} className="settings-section pane"
        id={`settings-section-${group.id}`} {...(needle ? { "aria-label": foundIn(group.id, tr) }
          : { role: "tabpanel", "aria-labelledby": `settings-tab-${page.parts[0]}` })}>
        <h2 className="pane-title"><Icon name={group.id === "works" ? "box" : pageOf(group.id).icon} size={14} />
          {foundIn(group.id, tr)}</h2>
        {grouped(group.items).map((card) =>
          <SettingsCard key={`${card.group}-${card.items[0].id}`} group={card.group} items={card.items} />)}
      </section>)}
    </div>
  </SettingsFrame>;
}

const pageName = ({ parts: [first] }: SettingsPageOf, tr: ReturnType<typeof useT>) => tr(`web.settings.page.${first}`);

/** The page, and the tab of it, that a search found something in. */
function foundIn(id: Found, tr: ReturnType<typeof useT>): string {
  if (id === "works") return tr("web.works");
  const page = pageOf(id);
  return page.parts.length > 1 ? `${pageName(page, tr)} › ${tr(`web.settings.tab.${id}`)}` : pageName(page, tr);
}

/** The settings that change which blocks are on, or what they cost. */
function weighsOnBlocks(view: RuntimeSettingsView | null): string | undefined {
  const keys = ["memory.enabled", "knowledge.enabled", "images.model", "tools.disabled", "tools.web_search"];
  if (!view) return undefined;
  return JSON.stringify(view.settings.filter(({ key }) => keys.includes(key)).map(({ value }) => value));
}

function sectionItems(id: Found, ctx: SectionContext, needle: string): Entry[] {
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
      <h3 className="set-sec-h">{tr(`web.settings.group.${group}`)}
        {hint && hint !== hintKey && <RowTip text={hint} />}</h3>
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

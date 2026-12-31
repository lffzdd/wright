import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import type { McpServerRow, PluginRow, RuntimeSettingsView, SkillFileRow, SkillFileView } from "../../../types";
import { confirmDialog } from "../../ui/dialogs";
import { HelpTip } from "../../ui/Drawer";
import { Icon } from "../../ui/Icon";
import { Tabs } from "../capability";
import { CapabilityTopbar } from "../CapabilityTopbar";
import { settingRows, TOOL_TABS, type ToolsTab } from "../settings/entries";
import { McpCard, type AddedServer } from "../settings/McpCard";
import { McpForm, type SavedServer } from "../settings/McpForm";
import type { LiveMcp } from "../settings/McpServerCard";
import { PluginDrawer } from "../settings/PluginDrawer";
import { PluginsCard } from "../settings/PluginsCard";
import {
  useMcpConfig, usePermissionDefaults, usePlugins, useReloadOnChange, useSecrets, useSkillFiles, useSkillSwitches,
} from "../settings/resources";
import { useBlocks, weighsOnBlocks } from "../settings/blocks/useBlocks";
import { Saved } from "../settings/SettingsFrame";
import { readShowKeys } from "../settings/showKeys";
import { usePluginInstall } from "../settings/usePluginInstall";
import { useRuntimeSettings, useSaveStatus } from "../settings/useRuntimeSettings";
import { noteOf, PageNotice } from "../shared";
import { NewSkill, SkillEditor } from "../SkillEditor";
import { BuiltinTools } from "./BuiltinTools";
import { PluginPage } from "./PluginPage";
import { SkillsTab } from "./SkillsTab";

/** Which tab is shown, and a group of tools that was asked for. */
export type ToolsPlace = {
  tab: ToolsTab; group?: string;
  /** Counts the times it was opened from elsewhere. */
  visit: number;
};

/** One thing up close, in place of the lists. */
type Detail =
  | { kind: "skill"; skill: SkillFileView } | { kind: "new-skill" }
  | { kind: "server"; server: McpServerRow } | { kind: "new-server" }
  | { kind: "plugin"; name: string };

export type ToolsHost = {
  place: ToolsPlace; onPlace: (place: ToolsPlace) => void;
  liveMcp?: LiveMcp;
  /** The settings can change what stands here. */
  settingsShown: boolean;
  onRuntimeSaved: (view: RuntimeSettingsView) => void;
  /** What new conversations answer with. */
  defaultModel: string;
};

/** Everything the agent can be given: what there is, whether it is on, and what it consists of. */
export function ToolsPage({
  place, onPlace, liveMcp, settingsShown, onRuntimeSaved, defaultModel, projectId, railToggle, sessionTitle, onBack,
}: ToolsHost & { projectId: string | null; railToggle: ReactNode; sessionTitle?: string; onBack: () => void }) {
  const tr = useT();
  const { tab } = place;
  const { notice, run, report } = useSaveStatus();
  const runtime = useRuntimeSettings(projectId, run, onRuntimeSaved);
  const secrets = useSecrets(run);
  const permissions = usePermissionDefaults(projectId, run);
  const switches = useSkillSwitches(projectId, run);
  const files = useSkillFiles(projectId, run);
  const mcp = useMcpConfig(projectId, run);
  const plugins = usePlugins(run);
  const blocks = useBlocks(projectId, run, () => { void runtime.reload(); }, defaultModel);
  const skillsChanged = () => { files.reload(); switches.reload(); };
  const pluginsChanged = () => { plugins.reload(); skillsChanged(); };
  const install = usePluginInstall(pluginsChanged);
  useReloadOnChange(weighsOnBlocks(runtime.view), blocks.reload);
  useReloadOnChange(settingsShown, () => {
    if (settingsShown) return;
    void runtime.reload();
    void blocks.reload();
    mcp.reload();
    permissions.reload();
  });

  const [detail, setDetail] = useState<Detail | null>(null);
  const [addingPlugin, setAddingPlugin] = useState(false);
  const [addedServer, setAddedServer] = useState<AddedServer>();
  /** The text of the open skill is not saved. */
  const unsaved = useRef(false);
  const scroll = useRef<HTMLDivElement>(null);
  const leftAt = useRef(0);
  const open = (next: Detail) => {
    if (!detail) leftAt.current = scroll.current?.scrollTop ?? 0;
    unsaved.current = false;
    setDetail(next);
  };
  // Back in the list, it stands where it was left.
  useLayoutEffect(() => { if (scroll.current) scroll.current.scrollTop = detail ? 0 : leftAt.current; }, [detail]);
  const close = async () => {
    if (unsaved.current && detail?.kind === "skill" && !await confirmDialog({
      title: tr("web.panel.skill_discard", { name: detail.skill.id }), danger: true,
    })) return;
    unsaved.current = false;
    setDetail(null);
  };
  const openTab = (next: ToolsTab) => {
    setDetail(null);
    setAddingPlugin(false);
    setAddedServer(undefined);
    leftAt.current = 0;
    if (scroll.current) scroll.current.scrollTop = 0;
    onPlace({ tab: next, visit: place.visit });
  };
  const serverSaved = (server?: SavedServer) => {
    setDetail(null);
    if (server) setAddedServer((before) => ({ ...server, nonce: (before?.nonce ?? 0) + 1 }));
  };

  const serverAdded = (server: SavedServer) => { openTab("mcp"); setAddedServer({ ...server, nonce: 1 }); };

  const attempt = async (work: () => Promise<void>) => {
    try { await work(); } catch (error) { report(noteOf(error)); }
  };
  const openSkill = (skill: SkillFileRow) => attempt(async () => {
    if (projectId) open({ kind: "skill", skill: await api.skillFile(projectId, skill.id, skill.scope) });
  });
  const removeSkill = (skill: SkillFileRow) => attempt(async () => {
    if (!projectId) return;
    const { file_count: count } = await api.skillFile(projectId, skill.id, skill.scope);
    if (!await confirmDialog({
      title: tr("web.panel.delete_skill_confirm", { name: skill.id, scope: tr(`web.panel.scope_tag_${skill.scope}`) }),
      message: count > 0 ? tr("web.panel.delete_skill_files", { count }) : undefined, danger: true,
    })) return;
    await api.deleteSkillFile(projectId, skill.id, skill.scope);
    skillsChanged();
  });
  const togglePlugin = ({ name }: PluginRow, enabled: boolean) => {
    void plugins.toggle(name, enabled).then((done) => { if (done) skillsChanged(); });
  };
  const removePlugin = async (plugin: PluginRow) => {
    const message = plugin.commit ? undefined : tr("web.plugins.remove_folder", { path: plugin.source });
    if (!await confirmDialog({ title: tr("web.plugins.remove_confirm", { name: plugin.name }), message, danger: true })) return;
    install.say("");
    if (!await plugins.remove(plugin.name)) return;
    setDetail(null);
    skillsChanged();
  };

  const field = { save: runtime.save, showKeys: readShowKeys(), hasProject: Boolean(projectId) };
  const ctx = { tr, projectId, runtime, run, field, secrets, permissions, blocks,
    row: settingRows({ tr, projectId, runtime, field }) };
  const pluginRows = plugins.data?.plugins ?? [];
  const openPlugin = (name: string) => { install.say(""); open({ kind: "plugin", name }); };
  const lists: Record<ToolsTab, () => ReactNode> = {
    tools: () => <BuiltinTools ctx={ctx} unfold={place.group} />,
    mcp: () => <McpCard mcp={mcp} live={liveMcp} plugins={pluginRows} blocks={blocks} added={addedServer}
      onOpen={(server) => open({ kind: "server", server })} onOpenPlugin={openPlugin} />,
    skills: () => <SkillsTab files={files} switches={switches} blocks={blocks}
      onOpen={projectId ? (skill) => { void openSkill(skill); } : undefined}
      onRemove={(skill) => { void removeSkill(skill); }} />,
    plugins: () => <PluginsCard plugins={plugins} install={install} adding={addingPlugin}
      onAdded={() => setAddingPlugin(false)} onOpen={openPlugin} onToggle={togglePlugin}
      onRemove={(plugin) => { void removePlugin(plugin); }}
      servers={{ mcp, keysGoTo: secrets.data?.storage, onAdded: serverAdded }} />,
  };
  const add: Partial<Record<ToolsTab, [string, () => void]>> = {
    mcp: ["web.mcp.add", () => open({ kind: "new-server" })],
    // It is a file, which goes into a folder.
    skills: projectId ? ["web.panel.new_skill", () => open({ kind: "new-skill" })] : undefined,
    plugins: ["web.plugins.add", () => { install.say(""); setAddingPlugin(true); }],
  };
  const adds = add[tab];
  const shownPlugin = detail?.kind === "plugin" ? pluginRows.find(({ name }) => name === detail.name) : undefined;

  return <>
    <CapabilityTopbar railToggle={railToggle} sessionTitle={sessionTitle} onBack={onBack}
      inside={detail ? { page: tr("web.tools"), name: nameOf(detail, tr), onLeave: () => { void close(); } } : undefined} />
    <section ref={scroll} className="tools-page settings" aria-label={tr("web.tools")}>
      <div hidden={Boolean(detail)}>
        <header className="tools-head"><div>
          <Tabs label={tr("web.tools")} value={tab} onChange={openTab}
            tabs={TOOL_TABS.map((value) => ({ value, label: tr(`web.tools.tab.${value}`) }))} />
          <HelpTip text={tr(`web.${tab}.intro`)} />
          <Saved notice={notice} />
          {adds && <button type="button" className="button sbtn" disabled={tab === "plugins" && addingPlugin} onClick={adds[1]}>
            <Icon name="plus" size={14} />{tr(adds[0])}</button>}
        </div></header>
        <div className="tools-body">
          {notice.tone === "error" && !detail && <PageNotice notice={notice} />}
          {runtime.error && <p className="settings-problem" role="alert">{runtime.error}</p>}
          {lists[tab]()}
        </div>
      </div>
      {detail && <div className="tools-body tools-detail">
        {notice.tone === "error" && <PageNotice notice={notice} />}
        {detail.kind === "new-skill" && projectId && <NewSkill projectId={projectId} onCancel={() => setDetail(null)}
          onSaved={() => { setDetail(null); skillsChanged(); }} />}
        {detail.kind === "skill" && projectId && <SkillEditor
          key={`${detail.skill.scope}-${detail.skill.id}-${detail.skill.revision}`} projectId={projectId} skill={detail.skill}
          onUnsaved={(value) => { unsaved.current = value; }} onClose={() => { void close(); }}
          onSaved={(skill) => { open({ kind: "skill", skill }); skillsChanged(); }} />}
        {(detail.kind === "server" || detail.kind === "new-server") && <McpForm
          server={detail.kind === "server" ? detail.server : null} hasProject={Boolean(projectId)} mcp={mcp}
          onDone={serverSaved} />}
        {shownPlugin && <>
          <p className="mcp-copy-status" role="status">{install.notice}</p>
          {install.error && !install.shown && <p className="settings-problem" role="alert">{install.error}</p>}
          <PluginPage plugin={shownPlugin} busy={install.busy === shownPlugin.name}
            onToggle={(enabled) => togglePlugin(shownPlugin, enabled)}
            onUpdate={() => { void install.update(shownPlugin); }}
            onRemove={() => { void removePlugin(shownPlugin); }} />
        </>}
      </div>}
      {install.shown && <PluginDrawer shown={install.shown} install={install} />}
    </section>
  </>;
}

function nameOf(detail: Detail, tr: ReturnType<typeof useT>): string {
  if (detail.kind === "skill") return detail.skill.id;
  if (detail.kind === "server") return detail.server.name;
  if (detail.kind === "plugin") return detail.name;
  return tr(detail.kind === "new-skill" ? "web.panel.new_skill" : "web.mcp.add");
}

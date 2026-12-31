import { desktopApp } from "../../../app/desktop";
import { Graph } from "@phosphor-icons/react";
import { blockMissing, MissingBlock } from "./blocks/MissingBlock";
import type { ReactNode } from "react";
import { formatShortcut } from "../../../app/shortcuts";
import { getLocale } from "../../../i18n";
import { confirmDialog } from "../../ui/dialogs";
import { Segmented, Switch } from "../capability";
import { SettingsEnvRow, SettingsFileRow, type SettingsFile } from "./AdvancedDetails";
import { AccentSwatches, MessageSizeSetting } from "./AppearanceControls";
import { note, present, settingTerms, type Entry, type SectionContext } from "./entries";
import { BackgroundCard } from "./BackgroundCard";
import { HooksCard } from "./HooksCard";
import { ImportCard } from "./ImportCard";
import { PhonesCard } from "./PhonesCard";
import { choiceLabel, RowTip, SettingRow, TextSetting } from "./fields";
import { HelpTip } from "../../ui/Drawer";
import { MemoryHelp } from "../memory/MemoryHelp";
import { KnowledgeSection } from "./KnowledgeSection";
import { FeatureModel } from "./FeatureModel";
import { kindModelEntry } from "./kindModels";
import { MemorySection } from "../memory/MemorySection";
import { modelRoleEntry } from "./ModelsSection";
import { EDITOR_IDS, EditorLogo, editorLabel, isEditorId } from "../../code/editorMeta";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { Select, type SelectOption } from "../../ui/Select";

/** A preference row: label, optional hint, control. */
function plainRow(label: string, control: ReactNode, hint?: string) {
  return <div className="settings-row srow">
    <div className="runtime-meta row-txt"><span className="settings-label row-t">{label}{hint && <RowTip text={hint} />}</span></div>
    <div className="row-ctl">{control}</div>
  </div>;
}

export function generalEntries(ctx: SectionContext): Entry[] {
  const { tr, appearance } = ctx;
  return present([
    ctx.row("ui.send_key", {
      control: ({ label, stored, disabled, apply }) => <SegmentedControl ariaLabel={label} disabled={disabled}
        value={(stored ?? ctx.runtime.item("ui.send_key")?.value) === "mod" ? "mod" : "enter"}
        onChange={apply} options={[
          { value: "enter", label: "Enter" },
          { value: "mod", label: formatShortcut("Mod+Enter") },
        ]} />,
    }, "sessions"),
    ctx.row("ui.restore_session", {}, "sessions"),
    ctx.row("session.auto_title", {}, "sessions"),
    ctx.row("session.keep_running", {}, "background"),
    { id: "background", group: "background", terms: `${tr("web.background.running")} ${tr("web.background.at_login")}`,
      node: <BackgroundCard run={ctx.run} /> },
    { id: "phones", group: "phones", terms: `${tr("web.phones.enabled")} ${tr("web.phones.relay")} ${tr("web.phones.pair")}`,
      node: <PhonesCard run={ctx.run} /> },
    { id: "import", group: "import", terms: `${tr("web.settings.group.import")} Claude Code Codex`,
      node: <ImportCard projectId={ctx.projectId} onImported={ctx.configurationApplied} /> },
    // The desktop app tells of the same itself, and has the switch in its menu.
    ...(desktopApp() ? [] : [ctx.row("ui.notifications", {
      control: ({ label, stored, disabled, apply }) => <Switch label={label}
        checked={typeof stored === "boolean" ? stored : ctx.runtime.item("ui.notifications")?.value === true}
        disabled={disabled} onChange={(enabled) => {
          if (enabled && typeof Notification !== "undefined" && Notification.permission === "default") {
            void Notification.requestPermission();
          }
          apply(enabled);
        }} />,
    }, "notifications")]),
    ctx.row("ui.approval_sound", {}, "notifications"),
    {
      id: "language", group: "language", terms: `${tr("web.language_label")} English 中文`,
      node: plainRow(tr("web.language_label"), <Select className="field-select short" ariaLabel={tr("web.language_label")}
        value={getLocale()} align="end" matchWidth
        onChange={(value) => { if (value === "en" || value === "zh-CN") appearance.apply({ interface_language: value }); }}
        options={[{ value: "en", label: "English" }, { value: "zh-CN", label: tr("web.settings.language.zh") }]} />),
    },
    ctx.row("session.reply_language", {}, "language"),
  ]);
}

export function appearanceEntries(ctx: SectionContext): Entry[] {
  const { tr, appearance } = ctx;
  const messageSize = ctx.runtime.item("ui.message_size");
  return present([
    {
      id: "theme", group: "theme", terms: `${tr("web.theme")} ${tr("web.theme.light")} ${tr("web.theme.dark")}`,
      node: <div className="settings-row srow stack">
        <div className="runtime-meta row-txt">
          <span className="settings-label row-t">{tr("web.settings.color_scheme")}</span>
        </div>
        <div className="themes" role="radiogroup" aria-label={tr("web.theme")}>
          {(["system", "light", "dark"] as const).map((theme) =>
            <button key={theme} type="button" className="th-card" role="radio" aria-checked={appearance.theme === theme}
              onClick={() => { if (appearance.theme !== theme) appearance.apply({ theme }); }}>
              <span className="th-prev" aria-hidden="true">
                {(theme === "system" ? ["light", "dark"] : [theme]).map((tone) =>
                  <span className={`tp tp-${tone === "light" ? "l" : "d"}${theme === "system" ? " half" : ""}`} key={tone}>
                    <i className="tp-sb"><b /><b /><b /></i>
                    <i className="tp-main"><b /><b /><b className="a" /><b className="s" /></i>
                  </span>)}
              </span>
              <span className="th-lbl"><span className="radio" aria-hidden="true" />{tr(`web.theme.${theme}`)}</span>
            </button>)}
        </div>
      </div>,
    },
    ctx.row("ui.accent", { control: (props) =>
      <AccentSwatches {...props} effective={String(ctx.runtime.item("ui.accent")?.value ?? "indigo")} /> }, "theme"),
    messageSize && {
      id: messageSize.key, group: "text", terms: settingTerms(tr, messageSize),
      node: <MessageSizeSetting key={ctx.projectId ?? ""} item={messageSize} ctx={ctx.field} />,
    },
    ctx.row("ui.mono_font", {}, "text"),
    ctx.row("ui.code_wrap", {}, "text"),
    ctx.row("ui.file_editor", {
      control: ({ label, stored, disabled, apply }) => {
        const value = String(stored ?? ctx.runtime.item("ui.file_editor")?.value ?? "auto");
        const editors = ctx.runtime.view?.editors;
        const detected = Boolean(editors);
        const installed = new Set(editors?.installed ?? []);
        const autoTarget = editors?.auto ?? null;
        const autoName = autoTarget ? editorLabel(tr, autoTarget) : tr("web.setting.ui.file_editor.system_default");
        const options: SelectOption[] = [
          {
            value: "auto",
            label: choiceLabel(tr, "ui.file_editor", "auto"),
            icon: <EditorLogo id={autoTarget} size={15} />,
            hint: detected ? tr("web.setting.ui.file_editor.auto_now", { editor: autoName }) : undefined,
          },
          ...EDITOR_IDS.map((id): SelectOption => {
            const available = !detected || installed.has(id);
            return {
              value: id,
              label: editorLabel(tr, id),
              icon: <EditorLogo id={id} size={15} />,
              disabled: !available,
              hint: available ? undefined : tr("web.setting.ui.file_editor.not_found"),
            };
          }),
        ];
        let valueLabel: string | undefined;
        if (value === "auto" && detected && autoTarget) {
          valueLabel = `${choiceLabel(tr, "ui.file_editor", "auto")} (${editorLabel(tr, autoTarget)})`;
        } else if (isEditorId(value) && detected && !installed.has(value)) {
          valueLabel = `${editorLabel(tr, value)} (${tr("web.setting.ui.file_editor.not_found")})`;
        }
        return <Select className="field-select" ariaLabel={label} value={value} disabled={disabled}
          align="end" matchWidth onChange={apply} options={options} valueLabel={valueLabel} />;
      },
    }, "text"),
    ctx.row("ui.terminal_dock", {
      control: ({ label, stored, disabled, apply }) => {
        const current = stored ?? ctx.runtime.item("ui.terminal_dock")?.value;
        const value = current === "bottom" ? "bottom" : "right";
        return <SegmentedControl ariaLabel={label} disabled={disabled} value={value} onChange={apply}
          options={["right", "bottom"].map((option) => ({
            value: option, label: choiceLabel(tr, "ui.terminal_dock", option),
          }))} />;
      },
    }, "terminal"),
    ctx.row("ui.reduce_motion", {}, "motion"),
    {
      id: "thought_style", group: "appearance",
      terms: `${tr("web.thought_style")} ${tr("web.thought_style.quiet")} ${tr("web.thought_style.lead")}`,
      node: plainRow(tr("web.thought_style"), <Segmented label={tr("web.thought_style")} value={appearance.thoughtStyle}
        onChange={(thought_style) => appearance.apply({ thought_style })}
        options={[
          { value: "quiet", label: tr("web.thought_style.quiet") },
          { value: "lead", label: tr("web.thought_style.lead") },
        ]} />, tr("web.thought_style_note")),
    },
    {
      id: "turn_steps", group: "appearance",
      terms: `${tr("web.turn_steps")} ${tr("web.turn_steps.fold")} ${tr("web.turn_steps.expand")}`,
      node: plainRow(tr("web.turn_steps"), <Segmented label={tr("web.turn_steps")} value={appearance.turnSteps}
        onChange={(turn_steps) => appearance.apply({ turn_steps })}
        options={[
          { value: "fold", label: tr("web.turn_steps.fold") },
          { value: "expand", label: tr("web.turn_steps.expand") },
        ]} />, tr("web.turn_steps_note")),
    },
    {
      id: "inspector", group: "appearance", terms: `${tr("web.inspector_open")} ${tr("web.panel.layout")}`,
      node: plainRow(tr("web.inspector_open"), <Switch label={tr("web.inspector_open")} checked={appearance.inspectorOpen}
        onChange={(next) => appearance.apply({ inspector_open: next })} />),
    },
  ]);
}

/** Turns memory or the knowledge base as a whole on or off, beside the title of its section. */
export function sectionSwitch(ctx: SectionContext, section: "memory" | "knowledge"): ReactNode {
  const item = ctx.runtime.item(`${section}.enabled`);
  return item && <SettingRow key={ctx.projectId ?? ""} item={item} ctx={ctx.field} showHeading={false} />;
}

/** The "?" beside the title of a section. */
export function sectionHelp(section: string, tr: SectionContext["tr"]): ReactNode {
  if (section === "memory") return <MemoryHelp />;
  if (section === "plugins") return <HelpTip text={tr("web.plugins.intro")} />;
  if (section === "tools") return <HelpTip text={tr("web.tools.intro")} />;
  if (section === "skills") return <HelpTip text={tr("web.skills.intro")} />;
  if (section === "mcp") return <HelpTip text={tr("web.mcp.intro")} />;
  return section === "knowledge" && <HelpTip text={tr("web.knowledge.intro")} />;
}

export function memoryEntries(ctx: SectionContext): Entry[] {
  // A server without the memory switches has memory on.
  const memoryOn = ctx.runtime.item("memory.enabled")?.value !== false;
  const missing = memoryOn && blockMissing(ctx.blocks, "memory");
  const offNote = memoryOn ? "" : ctx.tr("web.settings.memory_off");
  const options = present([
    ctx.searching && ctx.row("memory.enabled"),
    ...(memoryOn || ctx.searching ? [
      ctx.row("memory.auto_extract", { showHint: false }, "memory"),
      ctx.row("memory.recall", { showHint: false }, "memory"),
      ctx.searching ? kindModelEntry(ctx, "memory.embedding_model", "memory") : {
        id: "memory.embedding_model", terms: "",
        node: <FeatureModel ctx={ctx} setting="memory.embedding_model" words="web.memory.by_meaning"
          icon={<Graph size={18} aria-hidden="true" />} />,
      },
      // A search finds this one in Models.
      !ctx.searching && modelRoleEntry(ctx, "llm.memory_model", "memory"),
    ] : []),
  ]);
  if (ctx.searching) return options;
  // What is already remembered stays in view, and can be changed, while memory is off.
  return [{
    id: "memory", terms: "",
    node: <MemorySection projectId={ctx.projectId} openSession={ctx.openSession}
      note={missing ? <MissingBlock id="memory" blocks={ctx.blocks} /> : offNote}
      options={options.map((entry) => <div key={entry.id} className="settings-entry">{entry.node}</div>)} />,
  }];
}

export function knowledgeEntries(ctx: SectionContext): Entry[] {
  if (ctx.searching) {
    return present([
      ctx.row("knowledge.enabled"), ctx.row("knowledge.paths"),
      kindModelEntry(ctx, "knowledge.embedding_model"), kindModelEntry(ctx, "knowledge.rerank_model"),
    ]);
  }
  if (!ctx.runtime.item("knowledge.enabled")?.value) return [note("knowledge-off", ctx.tr("web.settings.knowledge_off"))];
  return present([
    blockMissing(ctx.blocks, "knowledge")
      && { id: "knowledge-missing", terms: "", node: <MissingBlock id="knowledge" blocks={ctx.blocks} /> },
    { id: "knowledge", terms: "", node: <KnowledgeSection ctx={ctx} /> },
  ]);
}

export function advancedEntries(ctx: SectionContext): Entry[] {
  const { tr, runtime } = ctx;
  const view = runtime.view;
  const environment = view?.environment ?? [];
  const files: SettingsFile[] = [
    { key: "settings", scope: "user", label: tr("web.settings.file.settings"), path: view?.paths.user },
    { key: "instructions", scope: "user", label: tr("web.settings.file.instructions"), path: view?.paths.instructions },
    { key: "permissions", scope: "user", label: tr("web.settings.file.permissions_kind"), path: ctx.permissions.data?.path },
    { key: "keys", scope: "user", label: tr("web.settings.file.keys"), path: ctx.secrets.data?.path },
    { key: "mcp", scope: "user", label: tr("web.settings.file.mcp"), path: ctx.mcp.data?.files.user?.path },
    { key: "project_settings", scope: "project", label: tr("web.settings.file.settings"), path: view?.paths.project },
    {
      key: "project_permissions", scope: "project", label: tr("web.settings.file.permissions_kind"),
      path: ctx.permissions.data?.project_path,
    },
    { key: "project_mcp", scope: "project", label: tr("web.settings.file.mcp"), path: ctx.mcp.data?.files.project?.path },
  ].filter((file): file is SettingsFile => Boolean(file.path));
  const inHost = runtime.item("sandbox.default_execution")?.value === "host";
  const legacyEgress = runtime.item("sandbox.egress")?.value === "legacy";
  const refreshItem = runtime.item("llm.model_list_refresh_hours");
  const requestDaysItem = runtime.item("logging.request_days");
  const confirmTrust = (key: string) => async (value: unknown) => {
    if (String(value) !== "true") return true;
    return confirmDialog({
      title: tr(`web.permissions.confirm.${key}`),
      message: tr(`web.permissions.confirm.${key}.hint`),
      danger: true,
    });
  };
  return present([
    ctx.row("sandbox.egress", {
      dim: inHost,
      control: ({ label, stored, disabled, apply }) => {
        const current = legacyEgress ? "legacy" : "proxy";
        const value = stored === "legacy" || stored === "proxy" ? stored : current;
        return <SegmentedControl value={value} ariaLabel={label} disabled={disabled}
          options={["proxy", "legacy"].map((option) => ({
            value: option, label: tr(`web.setting.choice.sandbox.egress.${option}`),
          }))}
          onChange={apply} />;
      },
    }),
    ctx.row("mcp.trust_project", { confirm: confirmTrust("mcp.trust_project") }),
    refreshItem && ctx.row("llm.model_list_refresh_hours", {
      control: (props) => <TextSetting item={refreshItem} {...props} suffix={tr("web.unit.hours")} />,
    }),
    ctx.row("logging.level"),
    requestDaysItem && ctx.row("logging.request_days", {
      control: (props) => <TextSetting item={requestDaysItem} {...props} suffix={tr("web.unit.days")} />,
    }),
    {
      id: "show-keys", terms: `${tr("web.settings.show_keys")} ${tr("web.settings.show_keys_hint")}`,
      node: plainRow(tr("web.settings.show_keys"), <Switch label={tr("web.settings.show_keys")} checked={ctx.showKeys}
        onChange={ctx.setShowKeys} />, tr("web.settings.show_keys_hint")),
    },
    ctx.row("hooks.config", {}, "hooks"),
    ctx.row("hooks.trust_project", { confirm: confirmTrust("hooks.trust_project") }, "hooks"),
    { id: "hooks-list", group: "hooks", terms: `${tr("web.hooks.title")} hooks`, node: <HooksCard hooks={ctx.hooks} /> },
    ...files.map((file) => ({
      id: `file-${file.scope}-${file.path}`,
      group: file.scope === "user" ? "files" : "project_files",
      terms: `${tr("web.settings.files")} ${file.label} ${file.path}`,
      node: <SettingsFileRow file={file} projectId={ctx.projectId} home={view?.paths.home}
        projectRoot={view?.paths.project_root} />,
    })),
    ...environment.map((item) => ({
      id: `env-${item.name}`,
      group: "environment",
      terms: `${tr("web.settings.group.environment")} ${item.name} ${item.description}`,
      node: <SettingsEnvRow item={item} />,
    })),
  ]);
}

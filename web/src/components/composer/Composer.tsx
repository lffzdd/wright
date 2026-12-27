import { ArrowUp, At, CaretDown, ChatCircleDots, Compass, Desktop, FolderSimple, GearSix, GitFork, Lightning, Paperclip, ShieldCheck, ShieldWarning, Square, Warning } from "@phosphor-icons/react";
import { FormEvent, type ReactNode, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { ModelOverview } from "../../types";
import { resolveCatalogModel } from "../panels/settings/modelCatalog";
import type { Effort } from "./effort";
import { EffortSlider } from "./EffortSlider";
import { buildComposerModelMenu, modelTriggerLeading } from "./buildModelMenu";
import { api } from "../../api";
import { formatShortcut } from "../../app/shortcuts";
import { useT } from "../../i18n";
import { commandAfter } from "../../protocol";
import type { Attachment, ExecutionMode, FileReference, McpServerView, ReasoningEffort, ViewState } from "../../types";
import type { Quote } from "../quote/quotes";
import { AttachmentChips } from "./AttachmentChips";
import { emptyDraft, hasDraftContent, type Draft } from "./draft";
import { MentionPopup } from "./MentionPopup";
import { nextMode } from "./nextMode";
import { type MentionItem, useMentionMenu } from "./useMentionMenu";
import { useFloatingAnchor } from "./useFloatingAnchor";
import { MenuButton } from "../ui/Menu";
import { Icon } from "../ui/Icon";
import { Select } from "../ui/Select";
import { permissionModeIconName } from "../permissions/permissionModes";
import { shortPath } from "../session/session";

export function EnvironmentChoice({
  sessionId, draft, updateDraft, git = false, workLabel = "",
}: {
  sessionId: string;
  draft: Draft;
  updateDraft: (sessionId: string, patch: (current: Draft) => Draft) => void;
  git?: boolean;
  workLabel?: string;
  compact?: boolean;
}) {
  const tr = useT();
  const local = (draft.environment ?? "local") === "local";
  const host = draft.execution_mode === "host";
  const setEnvironment = (environment: "local" | "worktree") => updateDraft(sessionId, (current) => ({ ...current, environment }));
  const setExecution = (execution_mode: ExecutionMode) => updateDraft(
    sessionId, (current) => ({ ...current, execution_mode, executionModeChosen: true }),
  );
  return <div className="environment-choice">
    <div className="environment-pills">
      {workLabel && <span className="env-pill static" title={workLabel}><FolderSimple size={13} /><span className="env-pill-text">{shortPath(workLabel)}</span></span>}
      <MenuButton className="env-pill" label={tr("web.environment_label")} title={tr("web.environment_label")} align="start" wide items={[
        { label: tr("web.work_here"), hint: tr("web.current_help"), checked: local, onSelect: () => setEnvironment("local") },
        { label: tr("web.isolated_option"), hint: git ? tr("web.isolated_help") : tr("web.isolated_requires_git"), checked: !local, disabled: !git, onSelect: () => setEnvironment("worktree") },
      ]}>{local ? <Desktop size={13} /> : <GitFork size={13} />}<span>{local ? tr("web.work_here") : tr("web.isolated_option")}</span><CaretDown size={10} weight="bold" /></MenuButton>
      <MenuButton className={`env-pill${host ? " warn" : ""}`} label={tr("web.execution_label")} title={tr("web.execution_label")} align="start" wide items={[
        { label: tr("web.execution.sandbox"), hint: tr("web.execution.sandbox_help"), checked: !host, onSelect: () => setExecution("sandbox") },
        { label: tr("web.execution.host"), hint: tr("web.execution.host_help"), checked: host, onSelect: () => setExecution("host") },
      ]}>{host ? <Warning size={13} /> : <ShieldCheck size={13} />}<span>{tr(host ? "web.execution.host" : "web.execution.sandbox")}</span><CaretDown size={10} weight="bold" /></MenuButton>
    </div>
    {host && <p className="hint environment-warning">{tr("web.execution.host_help")}</p>}
  </div>;
}

/** Image types the attachment endpoint accepts; anything else is uploaded as a document. */
const IMAGE_TYPES = new Set(["png", "jpeg", "webp", "gif", "bmp", "tiff", "avif"].map((kind) => `image/${kind}`));
const isImage = (file: File) => IMAGE_TYPES.has(file.type);

export { visibleModels } from "./visibleModels";

const MODES = ["agent", "plan", "ask"] as const;
const MODE_ICONS = {
  agent: <Lightning size={15} />,
  plan: <Compass size={15} />,
  ask: <ChatCircleDots size={15} />,
} as const;
const permIcon = (mode: string) => <Icon name={permissionModeIconName(mode)} size={15} />;

/** The keys worth knowing, shown where a session starts; Settings lists them all. */
export function ComposerHints({ sendWithModifier = false }: { sendWithModifier?: boolean }) {
  const tr = useT();
  const sendKey = sendWithModifier ? formatShortcut("Mod+Enter", true) : "↵";
  const newlineKey = sendWithModifier ? "↵" : formatShortcut("Shift+Enter", true);
  return <div className="composer-hints hint" aria-hidden="true">
    <span><kbd>{sendKey}</kbd>{tr("web.hint.send")}</span>
    <span><kbd>{newlineKey}</kbd>{tr("web.hint.newline")}</span>
    <span><kbd>/</kbd>{tr("web.hint.commands")}</span>
    <span><kbd>@</kbd>{tr("web.hint.files")}</span>
    <span><kbd>{formatShortcut("Shift+Tab")}</kbd>{tr("web.hint.mode")}</span>
  </div>;
}

export function Composer({
  sessionId, connection, draft, updateDraft, submit, cancel, cancelAll, sendWithModifier = false, running,
  waitingQuestion = false, models = [], currentModel = "", modelOverview, interactionMode = "agent",
  permissionMode = "default", executionMode = "sandbox", onPermissionPanel, onModel, effort, onEffort,
  onManageModels, onPolicy, projectId = null, chooseEnvironment = false, deferUploads = chooseEnvironment,
  git = false, workLabel = "", context, mcpServers, placeholder,
}: {
  sessionId: string;
  connection: ViewState["connection"];
  draft: Draft;
  updateDraft: (sessionId: string, patch: (current: Draft) => Draft) => void;
  submit: (commandId: string, prompt: string, attachmentIds: string[], documentIds?: string[], references?: FileReference[], quotes?: Quote[]) => Promise<"accepted" | "rejected" | "unknown">;
  cancel: () => Promise<void>;
  cancelAll?: () => Promise<void>;
  running: boolean;
  /** True when an ask_user question card sits directly above, so the composer dims subtly. */
  waitingQuestion?: boolean;
  models?: string[];
  currentModel?: string;
  modelOverview?: ModelOverview;
  interactionMode?: string;
  permissionMode?: string;
  executionMode?: ExecutionMode;
  sendWithModifier?: boolean;
  onManageModels?: () => void;
  onModel?: (model: string) => void;
  /** Left out when the model has no reasoning effort to set. */
  effort?: Effort;
  onEffort?: (effort: ReasoningEffort) => void;
  onPolicy?: (body: { interaction_mode?: string; permission_mode?: string }) => Promise<void>;
  /** Opens the rules and grants behind the permission mode. */
  onPermissionPanel?: () => void;
  /** Opens the side conversation. */
  projectId?: string | null;
  chooseEnvironment?: boolean;
  deferUploads?: boolean;
  git?: boolean;
  workLabel?: string;
  /** Context usage meter, shown beside the mode and model it depends on. */
  context?: ReactNode;
  /** Said in the empty box in place of the usual words. */
  placeholder?: string;
  /** Their prompts are offered as commands. */
  mcpServers?: McpServerView[];
}) {
  const tr = useT();
  const [uploading, setUploading] = useState(false);
  const {
    menu, results, menuError, menuLoading, listRef, open, close, refresh, openFile, step,
  } = useMentionMenu(sessionId, projectId, mcpServers);
  const composing = useRef(false);
  const composerRef = useRef<HTMLFormElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const anchor = useFloatingAnchor(Boolean(open && menu), composerRef);
  const [dragOver, setDragOver] = useState(false);
  const upload = async (files: FileList | File[]) => {
    const owner = sessionId;
    const selected = Array.from(files);
    if (!selected.length) return;
    if (deferUploads) {
      updateDraft(owner, (current) => ({
        ...current,
        localFiles: [
          ...(current.localFiles ?? []),
          ...selected.map((file) => ({ name: file.name, file, image: isImage(file) })),
        ],
      }));
      return;
    }
    setUploading(true);
    updateDraft(owner, (current) => ({ ...current, reason: "" }));
    const uploaded: Attachment[] = [];
    const documents: Array<{ id: string; filename: string }> = [];
    const errors: string[] = [];
    for (const file of selected) {
      try {
        if (isImage(file)) uploaded.push(await api.uploadAttachment(owner, file) as Attachment);
        else documents.push(await api.uploadDocument(owner, file));
      } catch (reason) { errors.push(reason instanceof Error ? reason.message : String(reason)); }
    }
    if (uploaded.length || documents.length) {
      updateDraft(owner, (current) => ({
        ...current,
        attachments: [...current.attachments, ...uploaded],
        documents: [...(current.documents ?? []), ...documents],
      }));
    }
    if (errors.length) updateDraft(owner, (current) => ({ ...current, reason: errors.join("; ") }));
    setUploading(false);
  };
  const hasInput = hasDraftContent(draft);
  const sending = useRef(false);
  const send = async (event?: FormEvent) => {
    event?.preventDefault();
    if (sending.current || uploading || draft.phase === "awaiting") return;
    const current = draft;
    if (!hasInput) return;
    sending.current = true;
    // Typed in full and sent before the menu came: it would open over the empty box and take the next Enter.
    close();
    try {
      const commandId = current.commandId && current.phase !== "rejected" ? current.commandId : crypto.randomUUID();
      const commandPrefix = current.command ? `/${current.command.replace(/^\/+/, "")}` : "";
      const prompt = [commandPrefix, current.prompt.trim()].filter(Boolean).join(" ");
      updateDraft(sessionId, (item) => ({ ...item, commandId, phase: "awaiting", reason: "" }));
      const outcome = await submit(
        commandId, prompt, current.attachments.map((item) => item.id),
        (current.documents ?? []).map((item) => item.id), current.references ?? [], current.quotes ?? [],
      );
      const settled = outcome === "accepted" || outcome === "rejected";
      const next = commandAfter(settled ? outcome : "disconnected");
      if (next.phase === "accepted") updateDraft(sessionId, (item) => item.commandId === commandId ? emptyDraft() : item);
      else updateDraft(sessionId, (item) => ({
        ...item,
        commandId: next.keepId ? commandId : null,
        phase: next.phase,
        reason: item.reason || (next.phase === "rejected"
          ? tr("web.command_rejected_hint")
          : tr("web.command_unknown_hint")),
      }));
    } finally {
      sending.current = false;
    }
  };
  // Where the cursor goes once a picked name is in the text: React would leave it at the end.
  const caretAfterPick = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (caretAfterPick.current === null) return;
    box.current?.setSelectionRange(caretAfterPick.current, caretAfterPick.current);
    caretAfterPick.current = null;
  }, [draft.prompt]);
  const applyMenu = (item: MentionItem) => {
    const node = box.current;
    const value = draft.prompt;
    const caret = node?.selectionStart ?? value.length;
    if (item.reference && !item.reference.path.includes("]")) {
      // The name stays in the sentence, where it says which file is meant; the server attaches the file.
      const before = `${value.slice(0, caret).replace(/(^|\s)[@/][^\s]*$/, "$1")}@[${item.reference.path}] `;
      caretAfterPick.current = before.length;
      updateDraft(sessionId, (current) => ({ ...current, prompt: before + value.slice(caret).replace(/^ /, "") }));
    } else if (item.reference) {
      // ``@[path]`` ends at the first bracket, so such a file is attached beside the text.
      const before = value.slice(0, caret).replace(/(^|\s)[@/][^\s]*$/, "$1");
      updateDraft(sessionId, (current) => ({
        ...current,
        prompt: before + value.slice(caret),
        references: [
          ...(current.references ?? []).filter((ref) => ref.path !== item.reference?.path),
          item.reference as FileReference,
        ],
      }));
    } else {
      const before = value.slice(0, caret).replace(/(^|\s)([@/])([^\s]*)$/, "$1");
      updateDraft(sessionId, (current) => ({ ...current, prompt: before + value.slice(caret), command: item.insert }));
    }
    close();
    node?.focus();
  };
  const insertAtMention = () => {
    const node = box.current;
    const caret = node?.selectionStart ?? draft.prompt.length;
    const end = node?.selectionEnd ?? caret;
    const before = draft.prompt.slice(0, caret);
    const prefix = before.length > 0 && !/\s$/.test(before) ? " " : "";
    const nextBefore = `${before}${prefix}@`;
    caretAfterPick.current = nextBefore.length;
    updateDraft(sessionId, (item) => ({ ...item, prompt: nextBefore + item.prompt.slice(end) }));
    openFile();
    node?.focus();
  };
  const offline = connection === "disconnected" || connection === "reconnecting" || connection === "closed";
  const composerMode = interactionMode === "agent" ? "auto" : interactionMode;
  const modelMenuItems = useMemo(
    () => (onModel ? buildComposerModelMenu(models, currentModel, modelOverview, tr, onModel) : []),
    [models, currentModel, modelOverview, tr, onModel],
  );
  const modelRow = resolveCatalogModel(modelOverview, currentModel);
  const modelTitle = modelRow ? `${modelRow.providerName} · ${modelRow.ref}` : currentModel;
  const level = effort && effort.current !== "default" ? tr(`web.setting.choice.llm.reasoning_effort.${effort.current}`) : "";
  const modelLabel = [modelRow?.name ?? currentModel, level].filter(Boolean).join(" · ");
  let placeholderKey = "web.message_placeholder";
  if (waitingQuestion) placeholderKey = "web.queue_while_question_placeholder";
  else if (running) placeholderKey = "web.queue_placeholder";
  return <form ref={composerRef} className={`composer${dragOver ? " drag" : ""}${waitingQuestion ? " is-subdued" : ""}`} data-mode={composerMode} data-perm={permissionMode || "default"} data-drop={tr("web.drop_files")} onDragEnter={(event) => { event.preventDefault(); setDragOver(true); }} onDragOver={(event) => { event.preventDefault(); setDragOver(true); }} onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node)) setDragOver(false); }} onDrop={(event) => { event.preventDefault(); setDragOver(false); if (event.dataTransfer.files?.length) upload(event.dataTransfer.files); }} onSubmit={(event) => { send(event).catch((reason) => updateDraft(sessionId, (item) => ({ ...item, phase: "unknown", reason: String(reason) }))); }}>
    <input ref={fileInput} className="file-input" type="file" multiple tabIndex={-1} aria-hidden="true" onChange={(event) => { if (event.target.files) upload(event.target.files); event.target.value = ""; }} />
    {open && menu && anchor && <MentionPopup
      menu={menu}
      results={results}
      menuError={menuError}
      listRef={listRef}
      anchor={anchor}
      title={tr(menu.kind === "command" ? "web.commands_title" : "web.reference_file")}
      hints={tr("web.mention_choose")}
      onPick={applyMenu}
    />}
    {chooseEnvironment && (
      <EnvironmentChoice sessionId={sessionId} draft={draft} updateDraft={updateDraft} git={git}
        workLabel={workLabel} />
    )}
    <AttachmentChips sessionId={sessionId} draft={draft} updateDraft={updateDraft} />
    <textarea ref={box} aria-label={tr("web.message")} rows={2} value={draft.prompt} placeholder={(!running && placeholder) || tr(placeholderKey)} onChange={(event) => {
      const value = event.target.value;
      updateDraft(sessionId, (item) => ({ ...item, prompt: value }));
      refresh(value, event.target.selectionStart);
    }} onSelect={(event) => {
      if (menu) refresh(event.currentTarget.value, event.currentTarget.selectionStart);
    }} onBlur={(event) => {
      if (!event.relatedTarget || !composerRef.current?.contains(event.relatedTarget as Node)) close();
    }} onPaste={(event) => {
      const data = event.clipboardData;
      if (!data) return;
      const direct = Array.from(data.files ?? []);
      const fromItems = direct.length ? direct : Array.from(data.items ?? [])
        .filter((item) => item.kind === "file")
        .map((item) => item.getAsFile())
        .filter((file): file is File => Boolean(file));
      if (!fromItems.length) return;
      event.preventDefault();
      upload(fromItems).catch(() => undefined);
    }} onCompositionStart={() => { composing.current = true; }}
    onCompositionEnd={() => { composing.current = false; }} onKeyDown={(event) => {
      // Enter confirms an IME candidate before it can submit a message or choose a mention.
      if (composing.current || event.nativeEvent.isComposing || event.keyCode === 229) return;
      if (event.key === "Backspace" && !draft.prompt && draft.command) {
        event.preventDefault();
        updateDraft(sessionId, (item) => ({ ...item, command: undefined }));
        return;
      }
      if (menu && event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); return; }
      if (menu && results.length) {
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault();
          step(event.key === "ArrowDown" ? 1 : -1);
          return;
        }
        const typedOut = menu.kind === "command" && menu.index === 0
          && results.some((item) => item.insert === draft.prompt.trim());
        if (event.key === "Enter" && typedOut && !sendWithModifier) {
          event.preventDefault();
          event.currentTarget.form?.requestSubmit();
          return;
        }
        if (event.key === "Enter" || event.key === "Tab") { event.preventDefault(); applyMenu(results[menu.index]); return; }
      }
      if (menu && (menuLoading || menuError) && event.key === "Enter") {
        // Allow immediate submit of a typed-out slash command (e.g. /compact) while the menu loads.
        const readyCommand = menu.kind === "command" && menuLoading && !sendWithModifier
          && /^\/[a-z][a-z0-9_-]*(?:\s.*)?$/i.test(draft.prompt.trim());
        event.preventDefault();
        if (readyCommand) { close(); event.currentTarget.form?.requestSubmit(); }
        return;
      }
      if (event.key === "Tab" && event.shiftKey && !menu && onPolicy) {
        event.preventDefault();
        onPolicy(nextMode(interactionMode, permissionMode, running)).catch(
          (error) => updateDraft(sessionId, (item) => ({ ...item, reason: String(error) })),
        );
        return;
      }
      if (event.key === "Enter" && !event.shiftKey && (!sendWithModifier || event.metaKey || event.ctrlKey)) {
        event.preventDefault();
        event.currentTarget.form?.requestSubmit();
      }
    }} />
    <div className="composer-actions cbar">
      <button type="button" className="icon-button" data-tip={tr("web.attach_file")} aria-label={tr("web.attach_file")} onClick={() => fileInput.current?.click()}><Paperclip size={15} /></button>
      <button type="button" className="icon-button composer-reference" data-tip={tr("web.reference_file")} aria-label={tr("web.reference_file")} onClick={insertAtMention}><At size={15} /></button>
      {onPolicy && <Select className={`select composer-pill pill select-mode mode mode-${interactionMode}`} ariaLabel={tr("web.interaction_mode")} title={`${tr(`web.mode_help.${interactionMode}`)} (${formatShortcut("Shift+Tab")})`} value={interactionMode} wide placement="above" menuHeader={tr("web.interaction_mode_menu_h")}
        onChange={(next) => onPolicy({ interaction_mode: next }).catch(
          (error) => updateDraft(sessionId, (item) => ({ ...item, reason: String(error) })),
        )}
        options={MODES.map((mode) => ({ value: mode, label: tr(`web.mode.${mode}`), hint: tr(`web.mode_menu.${mode}`), icon: MODE_ICONS[mode] }))} />}
      {onPolicy && interactionMode === "agent" && <Select className={`select composer-pill pill select-permissions perm-${permissionMode || "default"}`} wide placement="above" menuHeader={tr("web.permission_mode_menu_h")} ariaLabel={tr("web.permission_mode")}
        title={tr(permissionMode === "bypass" && executionMode === "host" ? "web.execution.host_bypass" : `web.perm_help.${permissionMode || "default"}`)}
        value={permissionMode || "default"} onChange={(next) => onPolicy({ permission_mode: next }).catch((error) => updateDraft(sessionId, (item) => ({ ...item, reason: String(error) })))}
        options={[
          ...(["default", "acceptEdits", "auto", "bypass"] as const).map((mode) => ({ value: mode, label: tr(`web.perm_short.${mode}`), hint: tr(`web.perm_menu.${mode}`), icon: permIcon(mode) })),
          ...(permissionMode === "plan" ? [{ value: "plan", label: tr("web.perm.plan"), hint: tr("web.perm_menu.plan"), icon: permIcon("plan") }] : []),
        ]}
        actions={onPermissionPanel && ["separator", { label: tr("web.permissions.open_panel"), onSelect: onPermissionPanel }]} />}
      {executionMode === "host" && <span className="composer-host pill" title={tr("web.execution.host_help")}><ShieldWarning size={13} weight="fill" aria-hidden="true" /><span className="composer-host-label">{tr("web.execution_short.host")}</span></span>}
      {onModel && <Select className="select composer-pill pill select-model" ariaLabel={tr("web.model")} value={currentModel}
        valueLabel={modelLabel || tr("web.model_choose")} title={modelTitle}
        leading={modelTriggerLeading(modelOverview, currentModel)}
        placement="above" wide menuHeader={tr("web.model_menu_h")} menuItems={modelMenuItems} onChange={onModel}
        menuHeaderAction={onManageModels && { label: tr("web.settings.manage_models"), icon: <GearSix size={14} />, onSelect: onManageModels }}
        menuFooter={effort && onEffort && <EffortSlider effort={effort} pick={onEffort} />} />}
      {!onModel && currentModel && <span className="composer-model-static pill">{currentModel}</span>}
      <span className="spacer" />
      {context && <span className="ctx-btn">{context}</span>}
      {running && !hasInput && <button type="button" className="send-button send stop" data-tip={`${tr("web.stop")} (${formatShortcut("Mod+Period")})`} aria-label={tr("web.stop")} onClick={() => { cancel().catch(() => undefined); }}><Square size={12} weight="fill" /></button>}
      {(!running || hasInput) && <button className="send-button send"
        data-tip={tr("web.send_shortcut", {
          action: draft.phase === "unknown" ? tr("web.retry") : tr("web.send"),
          key: formatShortcut(sendWithModifier ? "Mod+Enter" : "Enter", true),
        })}
        aria-label={draft.phase === "unknown" ? tr("web.retry") : tr("web.send")}
        disabled={uploading || draft.phase === "awaiting" || !hasInput}><ArrowUp size={15} weight="bold" /></button>}
    </div>
    {(draft.reason || uploading || draft.phase === "awaiting" || offline || (running && cancelAll)) && <div className="row-actions composer-primary-actions">
      <span className="hint composer-status" role={draft.phase === "rejected" || draft.phase === "unknown" ? "alert" : "status"}>{draft.reason || (uploading ? tr("web.uploading") : "") || (draft.phase === "awaiting" ? tr("web.awaiting_accept") : "") || (offline ? tr("web.offline_hint") : "")}</span>
      {draft.phase === "rejected" && onModel && !currentModel && onManageModels
        && <button type="button" className="text-button" onClick={onManageModels}>{tr("web.open_model_settings")}</button>}
      {running && cancelAll && <button type="button" className="button stop ghost" onClick={() => { cancelAll().catch(() => undefined); }}>{tr("web.stop_all")}</button>}
    </div>}
  </form>;
}

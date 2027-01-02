import { ArrowUp, At, ChatCircleDots, Compass, GearSix, Lightning, Paperclip, ShieldWarning, Square } from "@phosphor-icons/react";
import { type FormEvent, type ReactNode, useMemo, useRef, useState } from "react";
import type { ModelOverview } from "../../types";
import { resolveCatalogModel } from "../panels/settings/modelCatalog";
import { effortNames, type Effort } from "./effort";
import { EffortSlider } from "./EffortSlider";
import { buildComposerModelMenu, modelTriggerLeading } from "./buildModelMenu";
import { api } from "../../api";
import { formatShortcut } from "../../app/shortcuts";
import { useT } from "../../i18n";
import { commandAfter } from "../../protocol";
import type { Attachment, ExecutionMode, FileReference, McpServerView, ReasoningEffort, ViewState } from "../../types";
import type { Quote } from "../quote/quotes";
import { AttachmentChips } from "./AttachmentChips";
import { DictationButton, dictationKey, DictationStrip } from "./voice/Dictation";
import { insertSpoken } from "./voice/insertSpoken";
import { useDictation } from "./voice/useDictation";
import { emptyDraft, hasDraftContent, type Draft } from "./draft";
import { MentionPopup } from "./MentionPopup";
import { MessageBox, type MessageBoxHandle } from "./MessageBox";
import { nextMode } from "./nextMode";
import { MENTION, type MentionItem, useMentionMenu } from "./useMentionMenu";
import { useFloatingAnchor } from "./useFloatingAnchor";
import { Icon } from "../ui/Icon";
import { Select } from "../ui/Select";
import { permissionModeIconName } from "../permissions/permissionModes";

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

export function Composer({
  sessionId, connection, draft, updateDraft, submit, cancel, cancelAll, sendWithModifier = false, running,
  waitingQuestion = false, models = [], currentModel = "", modelOverview, interactionMode = "agent",
  permissionMode = "default", executionMode = "sandbox", onPermissionPanel, onModel, effort, onEffort,
  onManageModels, onPolicy, projectId = null, deferUploads = false,
  context, mcpServers, placeholder,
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
  deferUploads?: boolean;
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
  const composerRef = useRef<HTMLFormElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const box = useRef<MessageBoxHandle>(null);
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
  const applyMenu = (item: MentionItem) => {
    const { text, to } = box.current!.selection();
    const found = MENTION.exec(text.slice(0, to));
    const from = found ? found.index + found[1].length : to;
    const token = item.token ?? (item.reference?.path.includes("]") ? undefined : item.reference?.path);
    if (token) {
      // The name stays in the sentence, where it says what is meant; the server looks it up.
      box.current?.replace(from, text[to] === " " ? to + 1 : to, `@[${token}] `);
    } else {
      box.current?.replace(from, to, "");
      const { reference } = item;
      // ``@[path]`` ends at the first bracket, so such a file is attached beside the text.
      updateDraft(sessionId, (current) => {
        if (!reference) return { ...current, command: item.insert };
        const others = (current.references ?? []).filter(({ path }) => path !== reference.path);
        return { ...current, references: [...others, reference] };
      });
    }
    close();
    box.current?.focus();
  };
  const insertAtMention = () => {
    const { text, from, to } = box.current!.selection();
    box.current?.replace(from, to, /\S$/.test(text.slice(0, from)) ? " @" : "@");
    openFile();
    box.current?.focus();
  };
  const voice = useDictation({ sessionId, projectId, insert: (said) => {
    // Without the box, another session is in view by now: the words wait at the end of this one's draft.
    if (!box.current) {
      updateDraft(sessionId, (item) => (
        { ...item, prompt: insertSpoken(item.prompt, item.prompt.length, item.prompt.length, said).value }));
      return;
    }
    const { text, from, to } = box.current.selection();
    box.current.replace(from, to, insertSpoken(text, from, to, said).value.slice(from, to - text.length || undefined));
    box.current.focus();
  } });
  const offline = connection === "disconnected" || connection === "reconnecting" || connection === "closed";
  const composerMode = interactionMode === "agent" ? "auto" : interactionMode;
  const modelMenuItems = useMemo(
    () => (onModel ? buildComposerModelMenu(models, currentModel, modelOverview, tr, onModel) : []),
    [models, currentModel, modelOverview, tr, onModel],
  );
  const modelRow = resolveCatalogModel(modelOverview, currentModel);
  const modelTitle = modelRow ? `${modelRow.providerName} · ${modelRow.ref}` : currentModel;
  const level = effort && effortNames(effort, tr);
  /** Says whether the key was for the composer, and not for the text. */
  const onKeyDown = (event: KeyboardEvent): boolean => {
    if (event.key === "Backspace" && !draft.prompt && draft.command) {
      updateDraft(sessionId, (item) => ({ ...item, command: undefined }));
      return true;
    }
    if (menu && event.key === "Escape") {
      event.stopPropagation();
      close();
      return true;
    }
    if (menu && results.length) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        step(event.key === "ArrowDown" ? 1 : -1);
        return true;
      }
      const typedOut = menu.kind === "command" && menu.index === 0
        && results.some((item) => item.insert === draft.prompt.trim());
      if (event.key === "Enter" && typedOut && !sendWithModifier) {
        composerRef.current?.requestSubmit();
        return true;
      }
      if (event.key === "Enter" || event.key === "Tab") {
        applyMenu(results[menu.index]);
        return true;
      }
    }
    if (menu && (menuLoading || menuError) && event.key === "Enter") {
      // Allow immediate submit of a typed-out slash command (e.g. /compact) while the menu loads.
      const readyCommand = menu.kind === "command" && menuLoading && !sendWithModifier
        && /^\/[a-z][a-z0-9_-]*(?:\s.*)?$/i.test(draft.prompt.trim());
      if (readyCommand) { close(); composerRef.current?.requestSubmit(); }
      return true;
    }
    if (event.key === "Tab" && event.shiftKey && !menu && onPolicy) {
      onPolicy(nextMode(interactionMode, permissionMode, running)).catch(
        (error) => updateDraft(sessionId, (item) => ({ ...item, reason: String(error) })),
      );
      return true;
    }
    if (event.key === "Enter" && !event.shiftKey && (!sendWithModifier || event.metaKey || event.ctrlKey)) {
      composerRef.current?.requestSubmit();
      return true;
    }
    return false;
  };
  let placeholderKey = "web.message_placeholder";
  if (waitingQuestion) placeholderKey = "web.queue_while_question_placeholder";
  else if (running) placeholderKey = "web.queue_placeholder";
  return <form ref={composerRef} className={`composer${dragOver ? " drag" : ""}${waitingQuestion ? " is-subdued" : ""}`} data-mode={composerMode} data-perm={permissionMode || "default"} data-drop={tr("web.drop_files")} onDragEnter={(event) => { event.preventDefault(); setDragOver(true); }} onDragOver={(event) => { event.preventDefault(); setDragOver(true); }} onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node)) setDragOver(false); }} onDrop={(event) => { event.preventDefault(); setDragOver(false); if (event.dataTransfer.files?.length) upload(event.dataTransfer.files); }} onKeyDownCapture={(event) => { dictationKey(event, voice); }} onKeyUpCapture={(event) => { dictationKey(event, voice); }} onSubmit={(event) => { send(event).catch((reason) => updateDraft(sessionId, (item) => ({ ...item, phase: "unknown", reason: String(reason) }))); }}>
    <input ref={fileInput} className="file-input" type="file" multiple tabIndex={-1} aria-hidden="true" onChange={(event) => { if (event.target.files) upload(event.target.files); event.target.value = ""; }} />
    {open && menu && anchor && <MentionPopup
      menu={menu}
      results={results}
      menuError={menuError}
      listRef={listRef}
      anchor={anchor}
      title={tr(menu.kind === "command" ? "web.commands_title" : "web.mention_title")}
      hints={tr("web.mention_choose")}
      onPick={applyMenu}
    />}
    <AttachmentChips sessionId={sessionId} draft={draft} updateDraft={updateDraft} />
    <MessageBox ref={box} label={tr("web.message")} value={draft.prompt}
      placeholder={(!running && placeholder) || tr(placeholderKey)}
      onChange={(value, caret) => {
        updateDraft(sessionId, (item) => ({ ...item, prompt: value }));
        refresh(value, caret);
      }}
      onSelect={(value, caret) => { if (menu) refresh(value, caret); }}
      onBlur={(event) => { if (!composerRef.current?.contains(event.relatedTarget)) close(); }}
      onFiles={(files) => { upload(files).catch(() => undefined); }}
      onKeyDown={onKeyDown} />
    <DictationStrip voice={voice} onSettings={onManageModels} />
    <div className="composer-actions cbar">
      <button type="button" className="icon-button" data-tip={tr("web.attach_file")} aria-label={tr("web.attach_file")} onClick={() => fileInput.current?.click()}><Paperclip size={15} /></button>
      <button type="button" className="icon-button composer-reference" data-tip={tr("web.mention_title")} aria-label={tr("web.mention_title")} onClick={insertAtMention}><At size={15} /></button>
      <DictationButton voice={voice} />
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
        valueLabel={modelRow?.name || currentModel || tr("web.model_choose")} valueSuffix={level?.name}
        title={[modelTitle, level?.full].filter(Boolean).join(" · ")}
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

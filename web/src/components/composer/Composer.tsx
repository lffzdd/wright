import { ArrowUp, At, CaretDown, ChatCircleDots, Compass, Desktop, FolderSimple, GitFork, Lightning, Paperclip, PencilSimple, Shield, ShieldCheck, ShieldWarning, Square, Warning, X } from "@phosphor-icons/react";
import { FormEvent, type ReactNode, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { ModelOverview } from "../../types";
import { resolveCatalogModel } from "../panels/settings/modelCatalog";
import { buildComposerModelMenu, modelTriggerLeading } from "./buildModelMenu";
import { api } from "../../api";
import { useT } from "../../i18n";
import { commandAfter } from "../../protocol";
import type { Attachment, ExecutionMode, FileReference, McpServerView, ReasoningEffort, ViewState } from "../../types";
import { emptyDraft, type Draft } from "./draft";
import { MentionPopup } from "./MentionPopup";
import { nextMode } from "./nextMode";
import { type MentionItem, useMentionMenu } from "./useMentionMenu";
import { useFloatingAnchor } from "./useFloatingAnchor";
import { MenuButton } from "../ui/Menu";
import { Select } from "../ui/Select";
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
const PERM_ICONS = {
  default: <Shield size={15} />,
  acceptEdits: <PencilSimple size={15} />,
  auto: <ShieldCheck size={15} />,
  bypass: <Warning size={15} />,
  plan: <Compass size={15} />,
} as const;

/** The keys worth knowing, shown where a session starts; Settings lists them all. */
export function ComposerHints() {
  const tr = useT();
  return <div className="composer-hints hint" aria-hidden="true">
    <span><kbd>↵</kbd>{tr("web.hint.send")}</span>
    <span><kbd>⇧↵</kbd>{tr("web.hint.newline")}</span>
    <span><kbd>/</kbd>{tr("web.hint.commands")}</span>
    <span><kbd>@</kbd>{tr("web.hint.files")}</span>
    <span><kbd>!</kbd>{tr("web.hint.own_command")}</span>
    <span><kbd>⇧Tab</kbd>{tr("web.hint.mode")}</span>
    <span><kbd>{tr("web.shortcut_key", { key: "K" })}</kbd>{tr("web.hint.search")}</span>
  </div>;
}

export function Composer({
  sessionId, connection, draft, updateDraft, submit, cancel, cancelAll, sendWithModifier = false, running, models = [], currentModel = "", modelOverview, interactionMode = "agent", permissionMode = "default", executionMode = "sandbox", onModel, effort, onEffort, onManageModels, onPolicy,
  projectId = null, chooseEnvironment = false, deferUploads = chooseEnvironment, git = false, workLabel = "", context, mcpServers,
}: {
  sessionId: string;
  connection: ViewState["connection"];
  draft: Draft;
  updateDraft: (sessionId: string, patch: (current: Draft) => Draft) => void;
  submit: (commandId: string, prompt: string, attachmentIds: string[], documentIds?: string[], references?: FileReference[]) => Promise<"accepted" | "rejected" | "unknown">;
  cancel: () => Promise<void>;
  cancelAll?: () => Promise<void>;
  running: boolean;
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
  effort?: ReasoningEffort;
  onEffort?: (effort: ReasoningEffort) => void;
  onPolicy?: (body: { interaction_mode?: string; permission_mode?: string }) => Promise<void>;
  projectId?: string | null;
  chooseEnvironment?: boolean;
  deferUploads?: boolean;
  git?: boolean;
  workLabel?: string;
  /** Context usage meter, shown beside the mode and model it depends on. */
  context?: ReactNode;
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
  const sending = useRef(false);
  const send = async (event?: FormEvent) => {
    event?.preventDefault();
    if (sending.current || uploading || draft.phase === "awaiting") return;
    const current = draft;
    const hasInput = current.prompt.trim() || current.command || current.attachments.length
      || (current.documents ?? []).length || (current.references ?? []).length || (current.localFiles ?? []).length;
    if (!hasInput) return;
    sending.current = true;
    try {
      const commandId = current.commandId && current.phase !== "rejected" ? current.commandId : crypto.randomUUID();
      const commandPrefix = current.command ? `/${current.command.replace(/^\/+/, "")}` : "";
      const prompt = [commandPrefix, current.prompt.trim()].filter(Boolean).join(" ");
      updateDraft(sessionId, (item) => ({ ...item, commandId, phase: "awaiting", reason: "" }));
      const outcome = await submit(
        commandId, prompt, current.attachments.map((item) => item.id),
        (current.documents ?? []).map((item) => item.id), current.references ?? [],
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
  const offline = connection === "disconnected" || connection === "reconnecting" || connection === "closed";
  const composerMode = interactionMode === "agent" ? "auto" : interactionMode;
  const modelMenuItems = useMemo(
    () => (onModel ? buildComposerModelMenu(models, currentModel, modelOverview, tr, onModel, onManageModels,
      effort && onEffort ? { current: effort, pick: onEffort } : undefined) : []),
    [models, currentModel, modelOverview, tr, onModel, onManageModels, effort, onEffort],
  );
  const modelRow = resolveCatalogModel(modelOverview, currentModel);
  const modelTitle = modelRow ? `${modelRow.providerName} · ${modelRow.ref}` : currentModel;
  return <form ref={composerRef} className={`composer${dragOver ? " drag" : ""}`} data-mode={composerMode} data-perm={permissionMode || "default"} data-drop={tr("web.drop_files")} onDragEnter={(event) => { event.preventDefault(); setDragOver(true); }} onDragOver={(event) => { event.preventDefault(); setDragOver(true); }} onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node)) setDragOver(false); }} onDrop={(event) => { event.preventDefault(); setDragOver(false); if (event.dataTransfer.files?.length) upload(event.dataTransfer.files); }} onSubmit={(event) => { send(event).catch((reason) => updateDraft(sessionId, (item) => ({ ...item, phase: "unknown", reason: String(reason) }))); }}>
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
    {(draft.attachments.length > 0 || (draft.documents ?? []).length > 0 || (draft.references ?? []).length > 0 || (draft.localFiles ?? []).length > 0 || draft.command) && <div className="attachments chips">
      {draft.attachments.map((attachment) => <span className="att chip" key={attachment.id}><span>{attachment.filename}</span><button type="button" aria-label={tr("web.remove", { name: attachment.filename })} onClick={() => {
        const owner = sessionId;
        api.deleteAttachment(owner, attachment.id).then(() => {
          updateDraft(owner, (current) => ({
            ...current, attachments: current.attachments.filter((item) => item.id !== attachment.id),
          }));
        }).catch((error) => updateDraft(owner, (current) => ({ ...current, reason: String(error) })));
      }}><X size={10} /></button></span>)}
      {(draft.documents ?? []).map((document) => <span className="chip" key={document.id}>{document.filename}<button type="button" aria-label={tr("web.remove", { name: document.filename })} onClick={() => updateDraft(sessionId, (current) => ({ ...current, documents: (current.documents ?? []).filter((item) => item.id !== document.id) }))}><X size={10} /></button></span>)}
      {(draft.references ?? []).map((reference) => <span className="chip reference-chip" key={reference.path} title={tr("web.capture_hint")}><span className="chip-marker">@</span>{reference.path}<button type="button" aria-label={tr("web.remove", { name: reference.name })} onClick={() => updateDraft(sessionId, (current) => ({ ...current, references: (current.references ?? []).filter((item) => item.path !== reference.path) }))}><X size={10} /></button></span>)}
      {(draft.localFiles ?? []).map((file, index) => <span className="chip" key={`${file.name}-${index}`}>{file.name}<button type="button" aria-label={tr("web.remove", { name: file.name })} onClick={() => updateDraft(sessionId, (current) => ({ ...current, localFiles: (current.localFiles ?? []).filter((_, item) => item !== index) }))}><X size={10} /></button></span>)}
      {draft.command && <span className="chip command-chip"><span className="chip-marker">/</span>{draft.command.replace(/^\/+/, "")}<button type="button" aria-label={tr("web.remove", { name: draft.command })} onClick={() => updateDraft(sessionId, (current) => ({ ...current, command: null }))}><X size={10} /></button></span>}
    </div>}
    <textarea ref={box} aria-label={tr("web.message")} rows={2} value={draft.prompt} placeholder={running ? tr("web.queue_placeholder") : tr("web.message_placeholder")} onChange={(event) => {
      const value = event.target.value;
      updateDraft(sessionId, (item) => ({ ...item, prompt: value }));
      refresh(value, event.target.selectionStart);
    }} onCompositionStart={() => { composing.current = true; }}
    onCompositionEnd={() => { composing.current = false; }} onKeyDown={(event) => {
      // Enter confirms an IME candidate before it can submit a message or choose a mention.
      if (composing.current || event.nativeEvent.isComposing || event.keyCode === 229) return;
      if (menu && event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); return; }
      if (menu && results.length) {
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault();
          step(event.key === "ArrowDown" ? 1 : -1);
          return;
        }
        if (event.key === "Enter" || event.key === "Tab") { event.preventDefault(); applyMenu(results[menu.index]); return; }
      }
      if (menu && (menuLoading || menuError) && event.key === "Enter") { event.preventDefault(); return; }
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
      <button type="button" className="icon-button" title={tr("web.attach_file")} aria-label={tr("web.attach_file")} onClick={() => fileInput.current?.click()}><Paperclip size={15} /></button>
      <button type="button" className="icon-button" title={tr("web.reference_file")} aria-label={tr("web.reference_file")} onClick={() => { updateDraft(sessionId, (item) => ({ ...item, prompt: `${item.prompt}@` })); openFile(); box.current?.focus(); }}><At size={15} /></button>
      {onPolicy && <Select className={`select composer-pill pill select-mode mode mode-${interactionMode}`} ariaLabel={tr("web.interaction_mode")} title={`${tr(`web.mode_help.${interactionMode}`)} (⇧Tab)`} value={interactionMode} wide placement="above" menuHeader={tr("web.interaction_mode_menu_h")}
        onChange={(next) => onPolicy({ interaction_mode: next }).catch(
          (error) => updateDraft(sessionId, (item) => ({ ...item, reason: String(error) })),
        )}
        options={MODES.map((mode) => ({ value: mode, label: tr(`web.mode.${mode}`), hint: tr(`web.mode_menu.${mode}`), icon: MODE_ICONS[mode] }))} />}
      {onPolicy && interactionMode === "agent" && <Select className={`select composer-pill pill select-permissions perm-${permissionMode || "default"}`} wide placement="above" menuHeader={tr("web.permission_mode_menu_h")} ariaLabel={tr("web.permission_mode")}
        title={tr(permissionMode === "bypass" && executionMode === "host" ? "web.execution.host_bypass" : `web.perm_help.${permissionMode || "default"}`)}
        value={permissionMode || "default"} onChange={(next) => onPolicy({ permission_mode: next }).catch((error) => updateDraft(sessionId, (item) => ({ ...item, reason: String(error) })))}
        options={[
          ...(["default", "acceptEdits", "auto", "bypass"] as const).map((mode) => ({ value: mode, label: tr(`web.perm_short.${mode}`), hint: tr(`web.perm_menu.${mode}`), icon: PERM_ICONS[mode] })),
          ...(permissionMode === "plan" ? [{ value: "plan", label: tr("web.perm.plan"), hint: tr("web.perm_menu.plan"), icon: PERM_ICONS.plan }] : []),
        ]} />}
      {executionMode === "host" && <span className="composer-host pill" title={tr("web.execution.host_help")}><ShieldWarning size={13} weight="fill" aria-hidden="true" /><span className="composer-host-label">{tr("web.execution.host")}</span></span>}
      {onModel && <Select className="select composer-pill pill select-model" ariaLabel={tr("web.model")} value={currentModel}
        valueLabel={(modelRow?.name ?? currentModel) || tr("web.model_choose")} title={modelTitle}
        leading={modelTriggerLeading(modelOverview, currentModel)}
        placement="above" wide menuHeader={tr("web.model_menu_h")} menuItems={modelMenuItems} onChange={onModel} />}
      {!onModel && currentModel && <span className="composer-model-static pill">{currentModel}</span>}
      <span className="spacer" />
      {context && <span className="ctx-btn">{context}</span>}
      {running && !draft.prompt.trim() && <button type="button" className="send-button send stop" title={`${tr("web.stop")} (${tr("web.shortcut_key", { key: "." })})`} aria-label={tr("web.stop")} onClick={() => { cancel().catch(() => undefined); }}><Square size={12} weight="fill" /></button>}
      {(!running || draft.prompt.trim()) && <button className="send-button send" title={draft.phase === "unknown" ? tr("web.retry") : tr("web.send")} aria-label={draft.phase === "unknown" ? tr("web.retry") : tr("web.send")} disabled={uploading || draft.phase === "awaiting" || (!draft.prompt.trim() && !draft.command && !draft.attachments.length && !(draft.documents ?? []).length && !(draft.references ?? []).length && !(draft.localFiles ?? []).length)}><ArrowUp size={15} weight="bold" /></button>}
    </div>
    {(draft.reason || uploading || draft.phase === "awaiting" || offline || (running && cancelAll)) && <div className="row-actions composer-primary-actions">
      <span className="hint composer-status" role={draft.phase === "rejected" || draft.phase === "unknown" ? "alert" : "status"}>{draft.reason || (uploading ? tr("web.uploading") : "") || (draft.phase === "awaiting" ? tr("web.awaiting_accept") : "") || (offline ? tr("web.offline_hint") : "")}</span>
      {draft.phase === "rejected" && onModel && !currentModel && onManageModels
        && <button type="button" className="text-button" onClick={onManageModels}>{tr("web.open_model_settings")}</button>}
      {running && cancelAll && <button type="button" className="button stop ghost" onClick={() => { cancelAll().catch(() => undefined); }}>{tr("web.stop_all")}</button>}
    </div>}
  </form>;
}

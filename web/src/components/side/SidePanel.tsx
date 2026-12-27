import { useContext, useEffect, useRef, type KeyboardEvent } from "react";
import { composerConnection } from "../../app/browser";
import type { SideChat } from "../../app/useSideChat";
import { useT } from "../../i18n";
import type { ViewState } from "../../types";
import { effortOf } from "../composer/effort";
import { Composer } from "../composer/Composer";
import { hasDraftContent } from "../composer/draft";
import { RunStatus } from "../composer/RunStatus";
import { ContextRing } from "../session/ContextRing";
import { InteractionDock, QueuedCommands, Timeline } from "../timeline/Timeline";
import { confirmDialog } from "../ui/dialogs";
import { SideChatContext, type SideSettings } from "./sideContext";

const SUGGESTED = ["web.aside.suggest_now", "web.aside.suggest_why"] as const;

function Intro({ onAsk }: { onAsk: (text: string) => void }) {
  const tr = useT();
  return <div className="aside-intro">
    <p>{tr("web.aside.intro")}</p>
    {SUGGESTED.map((key) => <button key={key} type="button" className="button"
      onClick={() => onAsk(tr(key))}>{tr(key)}</button>)}
  </div>;
}

function SideComposer({ chat, state, settings }: { chat: SideChat; state: ViewState; settings: SideSettings }) {
  const tr = useT();
  const { session, context_breakdown: breakdown } = state;
  const running = ["running", "waiting_for_input", "queued"].includes(session.execution ?? "");
  const stop = async () => { await chat.cancelTurn(); };
  return <div className="composer-wrap"><div className="composer-inner">
    <RunStatus state={state} hideWaiting={state.pending_interactions.length > 0}
      onStop={hasDraftContent(chat.draft) ? () => { stop().catch(chat.fail); } : undefined} />
    <QueuedCommands items={state.queued_commands} onCancel={chat.cancelQueued} />
    <Composer key={session.session_id} sessionId={session.session_id} projectId={settings.projectId}
      sendWithModifier={settings.sendWithModifier} connection={composerConnection(state, false)}
      draft={chat.draft} updateDraft={chat.updateDraft} submit={chat.submit} cancel={stop} running={running}
      mcpServers={state.mcp_servers} executionMode={session.execution_mode ?? "sandbox"}
      models={settings.models} currentModel={session.model ?? ""} modelOverview={settings.modelOverview}
      onManageModels={settings.onManageModels} onModel={chat.changeModel}
      effort={effortOf(session)} onEffort={chat.changeEffort}
      placeholder={tr("web.aside.placeholder")}
      context={typeof breakdown?.total === "number" && <ContextRing
        total={breakdown.calibrated_used ?? breakdown.used ?? breakdown.total} limit={breakdown.limit} />} />
  </div></div>;
}

/**
 * The conversation beside the main one. It knows what the main one holds and has the same tools,
 * but it is a session of its own: neither waits for the other or is written to it.
 */
export function SidePanel({ active, takesFocus, focusRequest }: {
  /** Whether the pane is visible right now. */
  active: boolean;
  /** False on reload restore so the main composer keeps the cursor. */
  takesFocus: boolean;
  /** Changes whenever the box is asked for, as by the shortcut. */
  focusRequest: number;
}) {
  const tr = useT();
  const side = useContext(SideChatContext);
  const panel = useRef<HTMLDivElement>(null);
  const state = side?.chat.state ?? null;
  const open = side?.chat.open;
  const ready = state !== null;
  useEffect(() => { if (active && !ready) open?.(); }, [active, ready, open]);
  useEffect(() => {
    if (active && takesFocus && ready) panel.current?.querySelector<HTMLTextAreaElement>(".composer textarea")?.focus();
  }, [active, takesFocus, ready, focusRequest]);
  if (!side) return null;
  const { chat, settings } = side;
  const error = chat.error && <p className="form-error" role="alert">{chat.error}</p>;
  if (!state) return <div className="aside-chat" ref={panel}>
    {error || <p className="hint aside-opening" role="status">{tr("web.aside.opening")}</p>}
    {error && <button type="button" className="text-button aside-opening" onClick={chat.open}>{tr("web.retry")}</button>}
  </div>;
  const ask = (text: string) => { chat.submit(crypto.randomUUID(), text, []).catch(chat.fail); };
  const clear = () => {
    confirmDialog({
      title: tr("web.aside.clear_title"), message: tr("web.aside.clear_help"), confirmLabel: tr("web.aside.clear"),
      danger: true,
    }).then((ok) => { if (ok) chat.clear(); }).catch(chat.fail);
  };
  // Pressed in here, the key that stops a turn means this one, not the main task.
  const onKeyDown = (event: KeyboardEvent) => {
    if (!(event.metaKey || event.ctrlKey) || event.key !== ".") return;
    event.preventDefault();
    chat.cancelTurn().catch(chat.fail);
  };
  const started = Boolean(state.timeline?.length || state.active_turn);
  return <div className="aside-chat conversation" ref={panel} onKeyDown={onKeyDown}>
    {started && <div className="aside-head"><button type="button" className="text-button" onClick={clear}>
      {tr("web.aside.clear")}</button></div>}
    <Timeline key={state.session.session_id} state={state} quoteScope="side" followSeq={chat.sent}
      empty={<Intro onAsk={ask} />} messageActions={chat.messageActions} onViewChanges={settings.onViewChanges}
      onSuggest={(text) => chat.updateDraft(state.session.session_id, (current) => ({ ...current, prompt: text }))}>
      {(jump) => <>
        {jump}
        {error}
        <InteractionDock sessionId={state.session.session_id} root={state.session.execution_root}
          pending={state.pending_interactions} sendWithModifier={settings.sendWithModifier} respond={chat.respond} />
        <SideComposer chat={chat} state={state} settings={settings} />
      </>}
    </Timeline>
  </div>;
}

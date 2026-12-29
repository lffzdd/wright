import type { ReactNode } from "react";
import { api } from "../api";
import { editMessage } from "../components/cards/messageEdit";
import { rewindEntries, rewindImpact, rewindNotes } from "../components/session/session";
import type { MessageActions } from "../components/timeline/TurnBlock";
import { confirmDialog, type CheckOption } from "../components/ui/dialogs";
import { rewindDetailsNode } from "../components/ui/RewindDetails";
import { useT } from "../i18n";
import type { ViewState } from "../types";

type RewindDialog = { message: string; body?: ReactNode; check?: CheckOption };

/** Sending a message of the conversation again, as it was or changed; what came after it is dropped. */
export function useMessageRewrite({ state, ensureLive, onRewound, fail }: {
  state: ViewState | null;
  /** Opens a session that is only shown; returns the id to work with. */
  ensureLive: (sessionId: string) => Promise<string>;
  onRewound: () => void;
  fail: (error: unknown) => void;
}): Required<Pick<MessageActions, "regenerate" | "retry" | "edit" | "wake">> {
  const tr = useT();

  /**
   * Asks with ``ask``, then drops the turn and sends it again. ``ask`` gets the
   * dialog text and resolves to null when dismissed; "" resends the original.
   */
  const rewind = async (
    messageId: string,
    ask: (dialog: RewindDialog, clean: boolean) => Promise<string | null>,
  ) => {
    if (!state) return;
    const impact = rewindImpact(state.timeline ?? [], messageId);
    const liveId = await ensureLive(state.session.session_id);
    const plan = await api.rewindFiles(liveId, messageId);
    const { message, restorable } = rewindNotes(impact, plan);
    const display = rewindEntries(impact, plan, tr);
    const clean = !restorable && display.blocked.length === 0 && !display.shell;
    let restore = restorable;
    const check = { label: tr("web.rewind_restore"), initial: true, onChange: (value: boolean) => { restore = value; } };
    const body = !clean ? rewindDetailsNode(display) : undefined;
    const prompt = await ask({ message, body, check: restorable ? check : undefined }, clean);
    if (prompt === null) return;
    await api.rewind(liveId, {
      message_id: messageId, command_id: crypto.randomUUID(),
      ...(prompt ? { prompt } : {}),
      ...(restore ? { files_revision: plan.revision } : {}),
    });
    onRewound();
  };

  return {
    wake: ensureLive,
    regenerate: (messageId) => {
      rewind(messageId, async (dialog) => {
        const ok = await confirmDialog({ title: tr("web.regenerate_title"), ...dialog, confirmLabel: tr("web.regenerate") });
        return ok ? "" : null;
      }).catch(fail);
    },
    retry: (messageId) => {
      rewind(messageId, async (dialog, clean) => {
        // A clean failed turn (e.g. HTTP 500 with no file/shell side-effects) retries directly without a scary confirm.
        if (clean) return "";
        const ok = await confirmDialog({ title: tr("web.retry_title"), ...dialog, confirmLabel: tr("web.retry") });
        return ok ? "" : null;
      }).catch(fail);
    },
    edit: (messageId, text) => {
      rewind(messageId, async (dialog) => {
        const edited = await editMessage({ sessionId: state?.session.session_id ?? "", messageId, text, ...dialog });
        return edited === text ? "" : edited;
      }).catch(fail);
    },
  };
}

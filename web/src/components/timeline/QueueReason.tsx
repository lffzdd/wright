import { present, useT } from "../../i18n";
import type { ViewState } from "../../types";

/** The session of this list that a queued one waits for. */
export type QueueHolder = { title: string; needsYou: boolean; open: () => void };

/** Why a turn has not started, and the way to what it waits for when that waits for the person in turn. */
export function QueueReason({ session, holder }: { session: ViewState["session"]; holder?: QueueHolder }) {
  const tr = useT();
  if (holder?.needsYou) {
    return <p className="hint queue-reason" role="status">
      {tr("web.queued_on_you", { name: holder.title })}{" "}
      <button type="button" className="text-button" onClick={holder.open}>{tr("web.queued_open")}</button>
    </p>;
  }
  const names = { name: holder?.title || session.queue_name || "", pid: session.queue_pid ?? "" };
  return <p className="hint queue-reason" role="status">{tr("web.queued_reason", {
    reason: present(session.queue_code, names, session.queue_reason || tr("web.queued_default")),
  })}</p>;
}

import type { UiEvent, ViewState } from "./types";

/** The code an event itself carries, such as a common failure or a plain notice. */
export function ownCode(payload: UiEvent["payload"]): { code?: string; params?: Record<string, string> } {
  if (typeof payload.code !== "string" || !payload.code) return {};
  const raw = payload.params;
  const params = raw && typeof raw === "object" && !Array.isArray(raw)
    ? Object.fromEntries(Object.entries(raw as Record<string, unknown>).map(([key, value]) => [key, String(value)]))
    : undefined;
  return { code: payload.code, params };
}

// Locked against Python notice_display/notice_text by notice-contract.json.
function noticeMeta(event: UiEvent): { code?: string; params?: Record<string, string> } {
  if (event.type === "turn.failed") {
    const own = ownCode(event.payload);
    if (own.code) return own;
    return { code: "notice.turn_failed", params: { detail: String(event.payload.error || event.payload.status || "unknown error") } };
  }
  if (event.type === "turn.cancelled") return { code: "notice.turn_cancelled" };
  if (event.type === "system.checkpoint_error") {
    return { code: "notice.checkpoint_failed", params: { detail: String(event.payload.error || "unknown error") } };
  }
  if (event.payload.kind === "completion_rejected") return { code: "notice.completion_another" };
  if (event.payload.kind === "context_compact") {
    return { code: "notice.context_compact", params: { count: String(Math.trunc(Number(event.payload.folded_count || 0))) } };
  }
  return ownCode(event.payload);
}

function noticeText(event: UiEvent): string {
  if (event.type === "turn.failed") return `Turn failed: ${String(event.payload.error || event.payload.status || "unknown error")}`;
  if (event.type === "turn.cancelled") return "Turn cancelled.";
  if (event.type === "system.checkpoint_error") return `Checkpoint failed: ${String(event.payload.error || "unknown error")}`;
  if (event.type === "command.rejected") return String(event.payload.reason || "Command rejected");
  if (event.type === "task.updated") {
    const task = event.payload.task as Record<string, unknown> | undefined;
    return String(task?.description || event.payload.description || "Background task updated");
  }
  if (event.payload.kind === "completion_rejected") return "Completion check requested another attempt.";
  if (event.payload.kind === "context_compact") return "Older tool results were folded to save context.";
  return String(event.payload.text || "System notice");
}

/** Adds a system notice for the event, keeping the latest 50. */
export function addNotice(state: ViewState, event: UiEvent): ViewState {
  return {
    ...state,
    notices: [...state.notices, {
      id: event.event_id,
      type: event.type,
      kind: typeof event.payload.kind === "string" ? event.payload.kind : undefined,
      text: noticeText(event),
      ...noticeMeta(event),
    }].slice(-50),
  };
}

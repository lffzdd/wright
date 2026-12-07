import type { TimelineItem, UiEvent } from "./types";

/** Time a tool from its running event to its finish, so a live card shows how long it took. */
export function toolTiming(previous: TimelineItem, event: UiEvent): Partial<TimelineItem> {
  if (event.type === "tool.running" && !previous.running_since) return { running_since: event.emitted_at };
  if (event.type !== "tool.finished" || typeof previous.duration_ms === "number" || !previous.running_since) return {};
  const elapsed = Date.parse(event.emitted_at) - Date.parse(previous.running_since);
  return Number.isNaN(elapsed) || elapsed < 0 ? {} : { duration_ms: elapsed };
}

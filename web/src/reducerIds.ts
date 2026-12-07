import type { TimelineItem } from "./types";

type SavedId = { id: string; role: string };

const saved = (id: string) => /^msg_\d+$/.test(id);

function savedIds(payload: Record<string, unknown>, role: string): string[] {
  const list = Array.isArray(payload.message_ids) ? payload.message_ids as SavedId[] : [];
  return list.filter((entry) => entry?.role === role && typeof entry.id === "string").map((entry) => entry.id);
}

/**
 * Swap a finished turn's temporary ids for the saved message ids the server
 * sent, so fork, edit and regenerate work without reloading. A role is only
 * swapped when the counts line up; otherwise its items keep their ids.
 */
export function adoptSavedIds(
  timeline: TimelineItem[], turnId: string | undefined, payload: Record<string, unknown>,
): TimelineItem[] {
  if (!turnId) return timeline;
  const renames = new Map<string, string>();
  for (const role of ["user", "assistant"]) {
    const live = timeline.filter((item) => item.turn_id === turnId && item.kind === "text" && item.role === role
      && !saved(item.id));
    const ids = savedIds(payload, role);
    if (!live.length || live.length !== ids.length) continue;
    live.forEach((item, index) => renames.set(item.id, ids[index]));
  }
  if (!renames.size) return timeline;
  const taken = new Set(timeline.map((item) => item.id));
  return timeline.map((item) => {
    const id = renames.get(item.id);
    return id && !taken.has(id) ? { ...item, id } : item;
  });
}

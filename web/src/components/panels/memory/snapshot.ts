import type { Change, Episode, Fact, Matter, MemorySnapshot } from "./types";

type Raw = Record<string, unknown>;
const list = (value: unknown): Raw[] => (
  Array.isArray(value) ? value.filter((item): item is Raw => Boolean(item) && typeof item === "object") : []
);
const text = (value: unknown): string => {
  if (typeof value === "string") return value;
  return value === undefined || value === null ? "" : String(value);
};
const strings = (value: unknown): string[] => (Array.isArray(value) ? value.map(text).filter(Boolean) : []);

export function changesOf(raw: unknown): Change[] {
  return list(raw).map((item) => ({
    id: Number(item.id), at: text(item.at), actor: (text(item.actor) || "agent") as Change["actor"],
    action: text(item.action),
    target_id: text(item.target_id), target_type: (text(item.target_type) || "other") as Change["target_type"],
    scope: text(item.scope),
    summary: text(item.summary),
    fields: list(item.fields).map((field) => ({ name: text(field.name), before: field.before, after: field.after })),
    note: text(item.note), reverted: Boolean(item.reverted), forgotten: Boolean(item.forgotten),
    undoable: Boolean(item.undoable),
  }));
}

/** Fill gaps so a partial or older server response still renders. */
export function snapshotOf(raw: Raw): MemorySnapshot {
  return {
    project_id: text(raw.project_id),
    current_space: text(raw.current_space),
    spaces: list(raw.spaces).map((item) => ({
      id: text(item.id), type: text(item.type) as MemorySnapshot["spaces"][number]["type"], name: text(item.name),
    })),
    facts: list(raw.facts).map((item) => ({
      ...item,
      id: text(item.id), space_id: text(item.space_id), kind: (text(item.kind) || "reference") as Fact["kind"],
      subject: text(item.subject),
      content: text(item.content), why: text(item.why), session_id: text(item.session_id),
      origin: (text(item.origin) || "agent_inferred") as Fact["origin"],
      sensitivity: (text(item.sensitivity) || "none") as Fact["sensitivity"],
      tier: (text(item.tier) || "archived") as Fact["tier"],
      status: (text(item.status) || "active") as Fact["status"], markers: strings(item.markers),
      sources: strings(item.sources),
      created_at: text(item.created_at), updated_at: text(item.updated_at || item.created_at),
      valid_to: text(item.valid_to),
      superseded_by: text(item.superseded_by), last_used_at: text(item.last_used_at),
      use_count: Number(item.use_count) || 0,
      revision: Number(item.revision) || 1, shareable: Boolean(item.shareable),
    })),
    matters: list(raw.matters).map((item): Matter => ({
      id: text(item.id), space_id: text(item.space_id), title: text(item.title), progress: text(item.progress),
      next_step: text(item.next_step), status: (text(item.status) || "open") as Matter["status"],
      created_at: text(item.created_at), updated_at: text(item.updated_at || item.created_at),
      revision: Number(item.revision) || 1,
    })),
    episodes: list(raw.episodes).map((item): Episode => {
      const links = (item.links && typeof item.links === "object" ? item.links : {}) as Raw;
      return {
        id: text(item.id), space_id: text(item.space_id), session_id: text(item.session_id),
        goal: text(item.goal), status: text(item.status), outcome: text(item.outcome),
        created_at: text(item.created_at),
        links: { commits: strings(links.commits), prs: strings(links.prs) }, compacted: Boolean(item.compacted),
        lessons: list(item.lessons).map((lesson) => ({
          lesson: text(lesson.lesson), applies_when: text(lesson.applies_when),
        })),
      };
    }),
    changes: changesOf(raw.changes),
  };
}

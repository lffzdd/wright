import type { TimelineItem, TurnChanges } from "../../types";
import { toolCategory } from "../cards/toolKinds";

export type TurnFileChange = {
  path: string; additions: number; deletions: number; isNew?: boolean; deleted?: boolean; binary?: boolean;
};

export type TurnSummary = {
  toolCalls: number; files: number; additions: number; deletions: number; ended: "done" | "failed" | "cancelled" | "interrupted";
  fileChanges?: TurnFileChange[];
  /** Present only when the server reports turn totals. */
  elapsedMs?: number;
  inputTokens?: number;
  outputTokens?: number;
  /** Part of `inputTokens` the provider served from its prompt cache. */
  cacheReadTokens?: number;
  costUsd?: number;
  modelTurns?: number;
  suggestions?: string[];
};

function record(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" ? value as Record<string, unknown> : null;
}

function editCounts(item: TimelineItem): { additions: number; deletions: number } {
  const result = record(item.result);
  for (const source of [record(result?.display), record(result?.data), result]) {
    if (typeof source?.additions === "number" || typeof source?.deletions === "number") {
      return { additions: Number(source?.additions ?? 0), deletions: Number(source?.deletions ?? 0) };
    }
  }
  return { additions: 0, deletions: 0 };
}

function editPath(item: TimelineItem): string {
  const args = item.arguments ?? {};
  for (const key of ["path", "file", "file_path", "target"]) {
    if (typeof args[key] === "string" && args[key]) return args[key] as string;
  }
  return item.call_id || item.id;
}

const isAbsolute = (path: string) => /^(?:\/|[A-Za-z]:[\\/])/.test(path);

/**
 * The server's record of the turn: net lines, and files that commands and subagents changed.
 * It covers the project only, so edits of files elsewhere are kept from the steps.
 */
function recordedChanges(changes: TurnChanges, counted: TurnFileChange[]) {
  const recorded = changes.files.map((file): TurnFileChange => ({
    path: file.path, additions: file.additions, deletions: file.deletions,
    ...(file.kind === "add" && !file.renamed_from ? { isNew: true } : {}),
    ...(file.kind === "delete" ? { deleted: true } : {}),
    ...(file.binary ? { binary: true } : {}),
  }));
  const elsewhere = counted.filter((file) => isAbsolute(file.path)
    && !recorded.some((known) => file.path.replace(/\\/g, "/").endsWith(`/${known.path}`)));
  const total = (key: "additions" | "deletions") => (
    changes[key] + elsewhere.reduce((sum, file) => sum + file[key], 0)
  );
  return {
    fileChanges: [...recorded, ...elsewhere], files: changes.count + elsewhere.length,
    additions: total("additions"), deletions: total("deletions"),
  };
}

export const startsTurn = (item: TimelineItem) => (
  item.kind === "wake" || (item.kind === "text" && item.role === "user" && !item.interjection)
);

/**
 * What a finished turn did: tool calls made and files its successful edits
 * touched, keyed by turn id. Counts come only from the recorded steps, so a
 * turn with none still gets a summary line saying it is done.
 */
/**
 * The turn each item belongs to. Live items carry a turn id; history loaded
 * from disk does not, so a turn there runs from one prompt, or one event that
 * woke the agent, to the next.
 */
export function turnKeys(items: TimelineItem[]): string[] {
  let current = "";
  return items.map((item) => {
    if (startsTurn(item)) current = item.turn_id || `after:${item.id}`;
    // A compaction marker or a command of the person sits between turns and belongs to none.
    if (["compaction", "command", "moved", "imported"].includes(item.kind)) return "";
    return item.turn_id || current;
  });
}

export function summarizeTurns(items: TimelineItem[], keys = turnKeys(items)): Map<string, TurnSummary> {
  const turns = new Map<string, TurnSummary & {
    paths: Set<string>; byPath: Map<string, TurnFileChange>; recorded?: TurnChanges;
  }>();
  items.forEach((item, index) => {
    const key = keys[index];
    if (!key) return;
    let turn = turns.get(key);
    if (!turn) {
      turn = { toolCalls: 0, files: 0, additions: 0, deletions: 0, ended: "done", paths: new Set(), byPath: new Map() };
      turns.set(key, turn);
    }
    if (typeof item.turn_elapsed_ms === "number") turn.elapsedMs = item.turn_elapsed_ms;
    if (typeof item.model_turns === "number") turn.modelTurns = item.model_turns;
    if (item.turn_usage) {
      const usage = item.turn_usage;
      if (usage.input_tokens != null) turn.inputTokens = usage.input_tokens;
      if (usage.output_tokens != null) turn.outputTokens = usage.output_tokens;
      if (usage.cache_read_tokens != null) turn.cacheReadTokens = usage.cache_read_tokens;
      if (typeof usage.cost_usd === "number") turn.costUsd = usage.cost_usd;
    }
    if (item.turn_changes) turn.recorded = item.turn_changes;
    if (item.suggestions?.length) turn.suggestions = item.suggestions;
    if (item.kind === "status" && (item.status === "failed" || item.status === "cancelled" || item.status === "interrupted")) {
      turn.ended = item.status;
    }
    if (item.kind !== "tool" && item.kind !== "shell" && item.kind !== "edit") return;
    turn.toolCalls += 1;
    if (toolCategory(item.name || item.kind, item.kind) !== "edits" || item.phase !== "succeeded") return;
    const path = editPath(item);
    turn.paths.add(path);
    const counts = editCounts(item);
    turn.additions += counts.additions;
    turn.deletions += counts.deletions;
    const display = record(item.result?.display ?? item.result?.data);
    const existing = turn.byPath.get(path) ?? { path, additions: 0, deletions: 0 };
    const isNew = existing.isNew || display?.is_new === true || display?.created === true;
    turn.byPath.set(path, {
      path,
      additions: existing.additions + counts.additions,
      deletions: existing.deletions + counts.deletions,
      ...(isNew ? { isNew: true } : {}),
    });
  });
  const out = new Map<string, TurnSummary>();
  for (const [id, { paths, byPath, recorded, ...turn }] of turns) {
    const counted = [...byPath.values()].sort((a, b) => a.path.localeCompare(b.path));
    const { fileChanges, ...totals } = recorded ? recordedChanges(recorded, counted)
      : { fileChanges: counted, files: paths.size };
    out.set(id, { ...turn, ...totals, ...(fileChanges.length ? { fileChanges } : {}) });
  }
  return out;
}

import { useCallback, useEffect, useRef, useState } from "react";
import { emptyDraft, hasDraftContent, type Draft } from "../components/composer/draft";
import type { Quote } from "../components/quote/quotes";
import type { ExecutionMode, FileReference, ReasoningEffort } from "../types";

/** Choices made on the new-session screen; `model` and `effort` stay unset until someone picks one. */
export type DraftPolicy = {
  interaction_mode: string; permission_mode: string; model?: string; effort?: ReasoningEffort;
  /** The work it starts as, which useWorks adds; unset for Wright as the settings make it. */
  work?: string;
  /** The blocks it has instead of those of that work, for itself only. */
  blocks?: string[];
  /** The presets it can call on, where they are not those of its own. */
  works?: string[];
};
/** Where the composer keeps its text until the project is known. */
export const LOCAL_DRAFT = "draft:local";
export type UpdateDraft = (owner: string, patch: (current: Draft) => Draft) => void;

const STORAGE_KEY = "wright.drafts.v1";
const DRAFTS_KEPT = 30;

type StoredDraft = {
  prompt?: string;
  command?: string | null;
  references?: FileReference[];
  quotes?: Quote[];
  environment?: "local" | "worktree";
  branch?: string;
  execution_mode?: ExecutionMode;
  executionModeChosen?: boolean;
};

function hasStoredContent(draft: Draft): boolean {
  return Boolean(
    draft.prompt || draft.command || (draft.references?.length ?? 0) > 0 || (draft.quotes?.length ?? 0) > 0
    || draft.environment === "worktree" || draft.executionModeChosen,
  );
}

function loadStoredDrafts(): Record<string, Draft> {
  try {
    const raw = JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? "{}") as Record<string, StoredDraft>;
    if (!raw || typeof raw !== "object") return {};
    const out: Record<string, Draft> = {};
    for (const [key, saved] of Object.entries(raw)) {
      if (!saved || typeof saved !== "object") continue;
      const mode: ExecutionMode = saved.execution_mode === "host" ? "host" : "sandbox";
      const base = emptyDraft(mode);
      out[key] = {
        ...base,
        prompt: typeof saved.prompt === "string" ? saved.prompt : "",
        command: typeof saved.command === "string" ? saved.command : null,
        references: Array.isArray(saved.references) ? saved.references : [],
        quotes: Array.isArray(saved.quotes) ? saved.quotes : [],
        environment: saved.environment === "worktree" ? "worktree" : "local",
        ...(typeof saved.branch === "string" ? { branch: saved.branch } : {}),
        execution_mode: mode,
        ...(saved.executionModeChosen ? { executionModeChosen: true } : {}),
      };
    }
    return out;
  } catch {
    return {};
  }
}

function persistDrafts(drafts: Record<string, Draft>) {
  try {
    const entries = Object.entries(drafts)
      .filter(([, draft]) => hasStoredContent(draft))
      .slice(-DRAFTS_KEPT)
      .map(([key, draft]): [string, StoredDraft] => [key, {
        ...(draft.prompt ? { prompt: draft.prompt } : {}),
        ...(draft.command ? { command: draft.command } : {}),
        ...(draft.references?.length ? { references: draft.references } : {}),
        ...(draft.quotes?.length ? { quotes: draft.quotes } : {}),
        ...(draft.environment === "worktree" ? { environment: "worktree", ...(draft.branch ? { branch: draft.branch } : {}) } : {}),
        ...(draft.executionModeChosen ? { execution_mode: draft.execution_mode, executionModeChosen: true } : {}),
      }]);
    if (entries.length) sessionStorage.setItem(STORAGE_KEY, JSON.stringify(Object.fromEntries(entries)));
    else sessionStorage.removeItem(STORAGE_KEY);
  } catch { /* storage unavailable */ }
}

/**
 * Unsent composer text, attachments and options, keyed by session id (or
 * `draft:<project>` before a session exists). New drafts start from the
 * defaults in Settings → Permissions until the person picks otherwise.
 */
export function useDrafts() {
  const [drafts, setDrafts] = useState<Record<string, Draft>>(loadStoredDrafts);
  const draftsRef = useRef(drafts);
  draftsRef.current = drafts;
  useEffect(() => { persistDrafts(drafts); }, [drafts]);
  const [draftPolicy, setDraftPolicy] = useState<DraftPolicy>({ interaction_mode: "agent", permission_mode: "default" });
  const defaultExecution = useRef<ExecutionMode>("sandbox");
  const permissionChosen = useRef(false);

  // The project's draft that took over from the local one.
  const adopted = useRef("");

  const updateDraft: UpdateDraft = useCallback((from, patch) => {
    // A key pressed just as the project arrives still names the local draft.
    const owner = from === LOCAL_DRAFT && adopted.current ? adopted.current : from;
    setDrafts((current) => {
      const previous = current[owner] ?? emptyDraft(defaultExecution.current);
      return { ...current, [owner]: patch(previous) };
    });
  }, []);

  const draftFor = useCallback((owner: string) => drafts[owner] ?? emptyDraft(defaultExecution.current), [drafts]);

  /** Latest draft for async work that outlives a render. */
  const currentDraft = useCallback(
    (owner: string) => draftsRef.current[owner] ?? emptyDraft(defaultExecution.current),
    [],
  );

  const resetDraft = useCallback(
    (owner: string) => updateDraft(owner, () => emptyDraft(defaultExecution.current)),
    [updateDraft],
  );

  /** What was typed for a new conversation goes along to another folder, without what belongs to the first one. */
  const moveDraft = useCallback((from: string, to: string) => {
    if (from === to) return;
    setDrafts((current) => {
      const { [from]: typed, ...rest } = current;
      if (!typed || !hasDraftContent(typed)) return current;
      return { ...rest, [to]: { ...typed, references: [], environment: "local", branch: undefined } };
    });
  }, []);

  /** What was typed, or is being sent, before the project was known goes on as that project's draft. */
  const adoptLocalDraft = useCallback((owner: string) => {
    if (owner !== LOCAL_DRAFT && !draftsRef.current[owner]) adopted.current = owner;
    setDrafts((current) => {
      const { [LOCAL_DRAFT]: typed, ...rest } = current;
      if (!typed || owner === LOCAL_DRAFT || rest[owner]) return current;
      return { ...rest, [owner]: typed };
    });
  }, []);

  /** A new default applies to unsent drafts whose execution mode nobody picked. */
  const setDefaultExecution = useCallback((mode: ExecutionMode) => {
    defaultExecution.current = mode;
    setDrafts((current) => Object.fromEntries(Object.entries(current).map(([key, draft]) => [
      key, key.startsWith("draft:") && !draft.executionModeChosen ? { ...draft, execution_mode: mode } : draft,
    ])));
  }, []);

  const setDefaultPermission = useCallback((mode: string) => {
    if (!permissionChosen.current) setDraftPolicy((current) => ({ ...current, permission_mode: mode }));
  }, []);

  const chooseDraftPolicy = useCallback((body: Partial<DraftPolicy>) => {
    if (body.permission_mode) permissionChosen.current = true;
    setDraftPolicy((current) => ({ ...current, ...body }));
  }, []);

  return {
    draftsRef, draftPolicy, updateDraft, draftFor, currentDraft, resetDraft, moveDraft, adoptLocalDraft,
    setDefaultExecution, setDefaultPermission, chooseDraftPolicy,
  };
}

import { useCallback, useRef, useState } from "react";
import { emptyDraft, type Draft } from "../components/composer/draft";
import type { ExecutionMode } from "../types";

/** Choices made on the new-session screen; `model` stays unset until someone picks one. */
export type DraftPolicy = { interaction_mode: string; permission_mode: string; model?: string };
/** Where the composer keeps its text until the project is known. */
export const LOCAL_DRAFT = "draft:local";
export type UpdateDraft = (owner: string, patch: (current: Draft) => Draft) => void;

/**
 * Unsent composer text, attachments and options, keyed by session id (or
 * `draft:<project>` before a session exists). New drafts start from the
 * defaults in Settings → Permissions until the person picks otherwise.
 */
export function useDrafts() {
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const draftsRef = useRef(drafts);
  draftsRef.current = drafts;
  const [draftPolicy, setDraftPolicy] = useState<DraftPolicy>({ interaction_mode: "agent", permission_mode: "default" });
  const defaultExecution = useRef<ExecutionMode>("sandbox");
  const permissionChosen = useRef(false);

  const updateDraft: UpdateDraft = useCallback((owner, patch) => {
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

  /** What was typed before the project was known goes on as that project's draft. */
  const adoptLocalDraft = useCallback((owner: string) => setDrafts((current) => {
    const { [LOCAL_DRAFT]: typed, ...rest } = current;
    if (!typed || typed.phase !== "idle" || owner === LOCAL_DRAFT || rest[owner]) return current;
    return { ...rest, [owner]: typed };
  }), []);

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
    draftsRef, draftPolicy, updateDraft, draftFor, currentDraft, resetDraft, adoptLocalDraft,
    setDefaultExecution, setDefaultPermission, chooseDraftPolicy,
  };
}

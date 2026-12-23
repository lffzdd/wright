import type { Attachment, ExecutionMode, FileReference } from "../../types";

export type Draft = {
  prompt: string;
  attachments: Attachment[];
  documents?: Array<{ id: string; filename: string }>;
  references?: FileReference[];
  command?: string | null;
  mentions?: string[];
  commandId: string | null;
  clientRequestId?: string | null;
  boundSessionId?: string | null;
  environment?: "local" | "worktree";
  execution_mode?: ExecutionMode;
  executionModeChosen?: boolean;
  localFiles?: Array<{ name: string; file: File; image: boolean }>;
  phase: "idle" | "awaiting" | "accepted" | "rejected" | "unknown";
  reason: string;
};

/** A new draft; ``execution_mode`` starts from the user's default (sandbox.default_execution). */
export const emptyDraft = (execution_mode: ExecutionMode = "sandbox"): Draft => ({
  prompt: "", attachments: [], documents: [], references: [], command: null, mentions: [], commandId: null,
  clientRequestId: null, boundSessionId: null, environment: "local", execution_mode, localFiles: [], phase: "idle", reason: "",
});

/** The draft with a project file attached; a file already there is not added twice. */
export function withFileReference(draft: Draft, path: string, projectId: string): Draft {
  const references = draft.references ?? [];
  if (references.some((item) => item.path === path)) return draft;
  const name = path.split("/").pop() || path;
  return { ...draft, references: [...references, { kind: "file", path, name, project_id: projectId }] };
}

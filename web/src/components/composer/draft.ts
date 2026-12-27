import type { Quote } from "../quote/quotes";
import type { Attachment, ExecutionMode, FileReference } from "../../types";

export type Draft = {
  prompt: string;
  attachments: Attachment[];
  documents?: Array<{ id: string; filename: string }>;
  references?: FileReference[];
  /** Text taken from this conversation or the one beside it. */
  quotes?: Quote[];
  command?: string | null;
  mentions?: string[];
  commandId: string | null;
  clientRequestId?: string | null;
  boundSessionId?: string | null;
  environment?: "local" | "worktree";
  /** What a new worktree starts from; empty for the branch that is checked out. */
  branch?: string;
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

/** The draft with a request after what is typed already, and the file that goes with it. */
export function withRequest(draft: Draft, text: string, document?: { id: string; filename: string }): Draft {
  const typed = draft.prompt.trimEnd();
  const documents = draft.documents ?? [];
  return { ...draft, prompt: typed ? `${typed}\n\n${text}` : text, documents: document ? [...documents, document] : documents };
}

/** Whether the draft holds any text, command, attachment, or reference ready to submit. */
export function hasDraftContent(draft: Draft): boolean {
  return Boolean(
    draft.prompt.trim() || draft.command || draft.attachments.length
    || (draft.documents ?? []).length || (draft.references ?? []).length || (draft.quotes ?? []).length
    || (draft.localFiles ?? []).length,
  );
}

/** The draft with a project file attached, once; `lines` are named in the text instead, for the Agent to read. */
export function withFileReference(draft: Draft, path: string, projectId: string, lines?: string): Draft {
  if (lines) {
    const before = draft.prompt && !/\s$/.test(draft.prompt) ? `${draft.prompt} ` : draft.prompt;
    return { ...draft, prompt: `${before}\`${path}:${lines}\` ` };
  }
  const references = draft.references ?? [];
  if (references.some((item) => item.path === path)) return draft;
  const name = path.split("/").pop() || path;
  return { ...draft, references: [...references, { kind: "file", path, name, project_id: projectId }] };
}

const sameQuote = (a: Quote, b: Quote) => a.from === b.from && a.text === b.text && a.at === b.at && a.nth === b.nth;

/** The draft with a text quoted; the same one is not quoted twice. */
export function withQuote(draft: Draft, quote: Quote | null): Draft {
  const quotes = draft.quotes ?? [];
  if (!quote || quotes.some((item) => sameQuote(item, quote))) return draft;
  return { ...draft, quotes: [...quotes, quote] };
}

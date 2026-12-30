import { useState } from "react";
import { api } from "../api";
import type { Work, WorkDraft, WorkPatch } from "../types";

/** What a model put together for a sentence, and how the work was before. */
export type Drafted = { draft: WorkDraft; before: WorkPatch };

/** The first drafts of works. They are changes like any other: nothing is saved by them. */
export function useWorkDrafts({ change, untitled, onError }: {
  /** False when the work is not on the workbench any more. */
  change: (id: string, values: WorkPatch) => boolean;
  /** The name of a work that nobody has named. */
  untitled: string;
  onError: (error: unknown) => void;
}) {
  const [busy, setBusy] = useState<string[]>([]);
  const [drafted, setDrafted] = useState<Record<string, Drafted | undefined>>({});
  const forget = (id: string) => setDrafted((now) => ({ ...now, [id]: undefined }));
  return {
    busy: (id: string) => busy.includes(id),
    of: (id: string): Drafted | undefined => drafted[id],
    forget,
    /** It has another id once it is saved. */
    move: (from: string, to: string) => {
      if (from !== to) setDrafted((now) => ({ ...now, [to]: now[from], [from]: undefined }));
    },
    /** Put the work together from what it is to do. It happens once: from then on only the user changes it. */
    make: async (work: Work, wish: string, projectId: string | null) => {
      const { id, name, description, icon, color, blocks, starters } = work;
      setBusy((now) => [...now, id]);
      try {
        const draft = await api.draftWork(wish, projectId);
        const before = { name, description, icon, color, blocks, starters, instructions: wish };
        // What the user has already said about it stays.
        const values: WorkPatch = {
          ...draft.work, name: name === untitled ? draft.work.name : name,
          description: description || draft.work.description,
          starters: starters.length ? starters : draft.work.starters,
        };
        if (change(id, values)) setDrafted((now) => ({ ...now, [id]: { draft, before } }));
      } catch (error) { onError(error); } finally {
        setBusy((now) => now.filter((item) => item !== id));
      }
    },
    /** Back to the sentence, to say it another way. */
    undo: (id: string) => {
      const found = drafted[id];
      if (found && change(id, found.before)) forget(id);
    },
  };
}
export type WorkDrafts = ReturnType<typeof useWorkDrafts>;

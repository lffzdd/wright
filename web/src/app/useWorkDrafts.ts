import { useState } from "react";
import { api } from "../api";
import type { Work, WorkDraft, WorkPatch } from "../types";

/** What a model put together for a sentence, and how the work was before. */
export type Drafted = {
  draft: WorkDraft; before: WorkPatch;
  /** The draft that this one changed. */
  last?: Drafted;
  /** Whether the time that the user spoke of is set once the work is created. */
  timed: boolean;
};

/** What its first schedule is, by what the draft says; undefined where nobody spoke of a time. */
export function firstSchedule(work: Pick<Work, "name" | "description" | "starters">, drafted?: Drafted) {
  if (!drafted?.draft.when) return undefined;
  const { cron } = drafted.draft;
  const prompt = work.starters[0]?.prompt || work.description || work.name;
  return { name: work.name, prompt, trigger: cron ? { type: "cron", cron } : undefined };
}

const countOf = (drafted?: Drafted): number => drafted ? 1 + countOf(drafted.last) : 0;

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
    /** Another number whenever a model changed it, or that was taken back. */
    count: (id: string) => countOf(drafted[id]),
    of: (id: string): Drafted | undefined => drafted[id],
    forget,
    /** Whether it is to start at the time that the user spoke of. */
    time: (id: string, timed: boolean) => setDrafted((now) => {
      const found = now[id];
      return found ? { ...now, [id]: { ...found, timed } } : now;
    }),
    /** The one that was drafted is saved now as `work`: its time is set, and the draft has done its part. */
    settle: async (id: string, work: Work, projectId: string) => {
      const found = drafted[id];
      const schedule = found?.timed ? firstSchedule(work, found) : undefined;
      forget(id);
      if (!schedule?.trigger || !projectId) return;
      try {
        await api.createSchedule(projectId, { ...schedule, action: "new", work: work.id, recovery_policy: "manual" });
      } catch (error) { onError(error); }
    },
    /** Put the work together from what it is to do. From then on it changes only when the user says so.
        `model` is the one that is asked. */
    make: async (work: Work, wish: string, projectId: string | null, model: string) => {
      const { id, name, description, icon, color, blocks, starters } = work;
      setBusy((now) => [...now, id]);
      try {
        const draft = await api.draftWork(wish, projectId, model);
        const before = { name, description, icon, color, blocks, starters, instructions: wish };
        // What the user has already said about it stays.
        const values: WorkPatch = {
          ...draft.work, name: name === untitled ? draft.work.name : name,
          description: description || draft.work.description,
          starters: starters.length ? starters : draft.work.starters,
          blocks: [...new Set([...blocks ?? [], ...draft.work.blocks])],
        };
        if (change(id, values)) setDrafted((now) => ({ ...now, [id]: { draft, before, timed: true } }));
      } catch (error) { onError(error); } finally {
        setBusy((now) => now.filter((item) => item !== id));
      }
    },
    /** Changes what is there by what the user says. Says whether it did. */
    refine: async (work: Work, wish: string, projectId: string | null, model: string): Promise<boolean> => {
      const { id, name, description, instructions, blocks, starters } = work;
      setBusy((now) => [...now, id]);
      try {
        const before = { name, description, instructions, blocks, starters };
        const draft = await api.draftWork(wish, projectId, model, { ...before, blocks: blocks ?? [] });
        const { name: called, description: does, instructions: told, starters: begins } = draft.work;
        // One that is not set up yet stays where it is still wanted.
        const waits = draft.reasons.filter((reason) => !reason.ready && blocks?.includes(reason.id));
        if (!change(id, {
          name: called, description: does, instructions: told, starters: begins,
          blocks: [...draft.work.blocks, ...waits.map((reason) => reason.id)],
        })) return false;
        setDrafted((now) => {
          const last = now[id];
          // When it starts is not a part of the work, so the model was not told.
          const times = !draft.when && last ? { when: last.draft.when, cron: last.draft.cron } : {};
          const timed = last?.timed ?? true;
          return { ...now, [id]: { draft: { ...draft, ...times }, before, last, timed } };
        });
        return true;
      } catch (error) { onError(error); return false; } finally {
        setBusy((now) => now.filter((item) => item !== id));
      }
    },
    /** Back to what was there before: the sentence, to say it another way, or the draft before this one. */
    undo: (id: string) => {
      const found = drafted[id];
      if (found && change(id, found.before)) setDrafted((now) => ({ ...now, [id]: found.last }));
    },
  };
}
export type WorkDrafts = ReturnType<typeof useWorkDrafts>;

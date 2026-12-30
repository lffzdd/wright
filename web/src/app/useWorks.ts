import { createContext, useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { useT } from "../i18n";
import type { ReasoningEffort, Work, WorkPatch } from "../types";
import type { DraftPolicy } from "./useDrafts";
import { useWorkDrafts } from "./useWorkDrafts";
import { DEFAULT_WORK, useWorkEditor } from "./useWorkEditor";

/** The works, and the one a new conversation starts with: Wright itself unless another was just picked. */
export function useWorks(booted: boolean, onError: (error: unknown) => void) {
  const tr = useT();
  const [saved, setSaved] = useState<Work[]>([]);
  const [chosen, choose] = useState(DEFAULT_WORK);
  const reload = useCallback(async () => {
    const answer = await api.works();
    setSaved(Array.isArray(answer?.works) ? answer.works : []);
  }, []);
  // The ready-made ones come in the language of the interface, so another language asks again.
  useEffect(() => { if (booted) reload().catch(() => undefined); }, [booted, reload, tr]);

  const works = useMemo((): Work[] => [{
    id: DEFAULT_WORK, name: tr("web.work.default"), description: tr("web.work.default_help"), icon: "cube", color: "gray",
    instructions: "", instruction_tokens: 0, model: "", effort: "", blocks: null, works: [], knowledge: [], servers: [], skills: [],
    mention_tokens: 0, builtin: true, changed: false,
    starters: [],
  }, ...saved], [saved, tr]);
  const find = (id?: string) => works.find((work) => work.id === (id || DEFAULT_WORK));
  const current = find(chosen) ?? works[0];

  const put = (work: Work) => setSaved((now) => (
    now.some(({ id }) => id === work.id) ? now.map((item) => item.id === work.id ? work : item) : [...now, work]
  ));
  /** Shows at once; what cannot be saved is taken back. Says whether it was saved. */
  const save = async (id: string, values: WorkPatch): Promise<boolean> => {
    setSaved((now) => now.map((work) => work.id === id ? { ...work, ...values } : work));
    try {
      put(await api.saveWork(id, values));
      return true;
    } catch (error) {
      onError(error);
      await reload().catch(() => undefined);
      return false;
    }
  };
  const create = async (values: WorkPatch): Promise<Work | null> => {
    try {
      const work = await api.newWork(values);
      put(work);
      return work;
    } catch (error) { onError(error); return null; }
  };
  const editor = useWorkEditor({ find, save, create, onError });
  const drafts = useWorkDrafts({ change: editor.change, untitled: tr("web.work.untitled"), onError });
  return {
    works, current, find, choose, reload, editor,
    effort: (current.effort || undefined) as ReasoningEffort | undefined,
    /** The drafts, with the work that a session made from them starts as. */
    asDraft: <T extends { draftPolicy: DraftPolicy }>(drafts: T): T => ({
      ...drafts, draftPolicy: { ...drafts.draftPolicy, work: current.id === DEFAULT_WORK ? undefined : current.id },
    }),
    save, drafts, create,
    /** Adds the work of a file that was looked at. */
    take: async (text: string): Promise<string> => {
      const { works: all, id } = await api.importWork(text);
      setSaved(all);
      return id;
    },
    remove: async (id: string) => {
      if (id === editor.id) editor.discard();
      try { setSaved((await api.deleteWork(id)).works); } catch (error) { onError(error); }
    },
  };
}
export type Works = ReturnType<typeof useWorks>;

/** The works, for what stands deep inside a conversation. */
export const WorksContext = createContext<Pick<Works, "find" | "save"> | null>(null);

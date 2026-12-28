import { createContext, useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { useT } from "../i18n";
import type { ReasoningEffort, Work, WorkPatch } from "../types";
import type { DraftPolicy } from "./useDrafts";
import { useWorkDrafts } from "./useWorkDrafts";

/** Wright as the settings make it: the work that is there without any other. */
export const DEFAULT_WORK = "wright";
const LAST_WORK = "wright.work";
const RECENT_WORKS = "wright.works.recent";
const STARTERS = ["explain", "fix_test", "review", "tests"];

function lastWork(): string {
  try { return localStorage.getItem(LAST_WORK) || DEFAULT_WORK; } catch { return DEFAULT_WORK; }
}

/** Ids of the works, the one used last first. */
export function recentWorks(): string[] {
  try {
    const kept: unknown = JSON.parse(localStorage.getItem(RECENT_WORKS) ?? "[]");
    return Array.isArray(kept) ? kept.map(String) : [];
  } catch { return []; }
}

function neverChose(): boolean {
  try { return !localStorage.getItem(LAST_WORK); } catch { return false; }
}

/** The works, and the one a new conversation starts with: the one used last. */
export function useWorks(booted: boolean, onError: (error: unknown) => void) {
  const tr = useT();
  const [saved, setSaved] = useState<Work[]>([]);
  const [chosen, setChosen] = useState(lastWork);
  const [first, setFirst] = useState(neverChose);
  /** The one on the workbench. */
  const [editing, setEditing] = useState(DEFAULT_WORK);
  const [saving, setSaving] = useState(0);
  const reload = useCallback(async () => {
    const answer = await api.works();
    setSaved(Array.isArray(answer?.works) ? answer.works : []);
  }, []);
  // The ready-made ones come in the language of the interface, so another language asks again.
  useEffect(() => { if (booted) reload().catch(() => undefined); }, [booted, reload, tr]);

  const works = useMemo((): Work[] => [{
    id: DEFAULT_WORK, name: tr("web.work.default"), description: tr("web.work.default_help"), icon: "cube", color: "gray",
    instructions: "", instruction_tokens: 0, model: "", effort: "", blocks: null, works: [], knowledge: [],
    mention_tokens: 0, builtin: true, changed: false,
    starters: STARTERS.map((key) => ({
      title: tr(`web.starter.${key}.title`), prompt: tr(`web.starter.${key}.prompt`),
    })),
  }, ...saved], [saved, tr]);
  const find = (id?: string) => works.find((work) => work.id === (id || DEFAULT_WORK));
  const current = find(chosen) ?? works[0];

  const choose = (id: string) => {
    setChosen(id);
    setFirst(false);
    try {
      localStorage.setItem(LAST_WORK, id);
      const recent = [id, ...recentWorks().filter((item) => item !== id)].slice(0, 20);
      localStorage.setItem(RECENT_WORKS, JSON.stringify(recent));
    } catch { /* storage unavailable */ }
  };
  const put = (work: Work) => setSaved((now) => (
    now.some(({ id }) => id === work.id) ? now.map((item) => item.id === work.id ? work : item) : [...now, work]
  ));
  /** Shows at once; what cannot be saved is taken back. Says whether it was saved. */
  const save = async (id: string, values: WorkPatch): Promise<boolean> => {
    setSaved((now) => now.map((work) => work.id === id ? { ...work, ...values } : work));
    setSaving((count) => count + 1);
    try {
      put(await api.saveWork(id, values));
      return true;
    } catch (error) {
      onError(error);
      await reload().catch(() => undefined);
      return false;
    } finally {
      setSaving((count) => count - 1);
    }
  };
  const drafts = useWorkDrafts({ save, untitled: tr("web.work.untitled"), onError });
  return {
    /** Nothing was ever chosen in this browser. */
    first,
    works, current, find, choose, reload, editing, edit: setEditing, saving: saving > 0,
    /** Which one the main area is about; empty while it is a conversation. */
    shown: (page: string | null, session: string | null) => {
      if (page === "workbench") return editing;
      return page || session ? "" : current.id;
    },
    effort: (current.effort || undefined) as ReasoningEffort | undefined,
    /** The drafts, with the work that a session made from them starts as. */
    asDraft: <T extends { draftPolicy: DraftPolicy }>(drafts: T): T => ({
      ...drafts, draftPolicy: { ...drafts.draftPolicy, work: current.id === DEFAULT_WORK ? undefined : current.id },
    }),
    save, drafts,
    create: async (values: WorkPatch): Promise<Work | null> => {
      try {
        const work = await api.newWork(values);
        put(work);
        return work;
      } catch (error) { onError(error); return null; }
    },
    /** Adds the work of a file that was looked at. */
    take: async (text: string): Promise<string> => {
      const { works: all, id } = await api.importWork(text);
      setSaved(all);
      return id;
    },
    remove: async (id: string) => {
      try { setSaved((await api.deleteWork(id)).works); } catch (error) { onError(error); }
    },
  };
}
export type Works = ReturnType<typeof useWorks>;

/** The works, for what stands deep inside a conversation. */
export const WorksContext = createContext<Pick<Works, "find" | "save"> | null>(null);

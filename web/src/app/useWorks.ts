import { createContext, useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { useT } from "../i18n";
import type { BlockPlace, ReasoningEffort, Work, WorkPatch, WorksView } from "../types";
import { fromBoard } from "../components/works/workBricks";
import type { MentionSources } from "../components/composer/mentionSources";
import type { DraftPolicy } from "./useDrafts";
import { useMixes } from "./useMixes";
import { useWorkDrafts } from "./useWorkDrafts";
import { DEFAULT_WORK, NEW_WORK, useWorkEditor } from "./useWorkEditor";
import { useInTurn } from "./useInTurn";

/** The works, and the one a new conversation starts with: Wright itself unless another was just picked. */
export function useWorks(booted: boolean, onError: (error: unknown) => void, projectKey: () => string) {
  const tr = useT();
  const [saved, setSaved] = useState<Work[]>([]);
  /** What the server says of the default; its name and blocks come from elsewhere. */
  const [base, setBase] = useState<Work>();
  const [chosen, setChosen] = useState(DEFAULT_WORK);
  const mixes = useMixes();
  const choose = (id: string) => { setChosen(id); mixes.choose(null); };
  const take = useCallback((view?: WorksView) => {
    setSaved(Array.isArray(view?.works) ? view.works : []);
    setBase(view?.default);
  }, []);
  const reload = useCallback(async () => {
    take(await api.works());
  }, [take]);
  // The ready-made ones come in the language of the interface, so another language asks again.
  useEffect(() => { if (booted) reload().catch(() => undefined); }, [booted, reload, tr]);

  const works = useMemo((): Work[] => [{
    id: DEFAULT_WORK, name: tr("web.work.default"), description: tr("web.work.default_help"), icon: "cube", color: "gray",
    instructions: base?.instructions ?? "", instruction_tokens: base?.instruction_tokens ?? 0,
    ready_instructions: base?.ready_instructions, changed: base?.changed ?? false, builtin: true,
    model: "", effort: "", blocks: null, works: [], knowledge: [], servers: [], skills: [], mention_tokens: 0, starters: [],
    layout: base?.layout,
  }, ...saved], [base, saved, tr]);
  const find = (id?: string) => works.find((work) => work.id === (id || DEFAULT_WORK));
  const current = find(chosen) ?? works[0];

  const inTurn = useInTurn();

  const put = (work: Work) => {
    if (work.id === DEFAULT_WORK) return setBase(work);
    return setSaved((now) => (
      now.some(({ id }) => id === work.id) ? now.map((item) => item.id === work.id ? work : item) : [...now, work]));
  };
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
  /** Where the blocks of a preset stand. It is no change of the preset, so it is kept at once. */
  const arrange = async (id: string, layout: BlockPlace[][] | null) => {
    if (layout) setSaved((now) => now.map((work) => work.id === id ? { ...work, layout, own_layout: true } : work));
    try { put(await inTurn(() => api.saveWork(id, { layout }))); } catch (error) {
      onError(error);
      await reload().catch(() => undefined);
    }
  };
  const create = async (values: WorkPatch): Promise<Work | null> => {
    try {
      const work = await api.newWork(values);
      put(work);
      return work;
    } catch (error) { onError(error); return null; }
  };
  const createDrafted = async (values: WorkPatch): Promise<Work | null> => {
    const work = await create(values);
    if (work) await drafts.settle(NEW_WORK, work, projectKey());
    return work;
  };
  const editor = useWorkEditor({ find, save, create: createDrafted, onError });
  const drafts = useWorkDrafts({ change: editor.change, untitled: tr("web.work.untitled"), onError });
  return {
    works, current, find, choose, reload, editor,
    effort: (current.effort || undefined) as ReasoningEffort | undefined,
    /** The drafts, with the work that a session made from them starts as. */
    asDraft: <T extends { draftPolicy: DraftPolicy }>(drafts: T): T => ({
      ...drafts, draftPolicy: {
        ...drafts.draftPolicy, work: current.id === DEFAULT_WORK ? undefined : current.id,
        ...(mixes.mix ? fromBoard([], mixes.mix.blocks) : { blocks: undefined, works: undefined }),
      },
    }),
    save, arrange, drafts, create, mixes,
    /** What it returns is whether the conversation began, and then the next one starts from its preset again. */
    begin: async <T,>(turn: Promise<T>): Promise<T> => {
      const outcome = await turn;
      if (outcome === "accepted") mixes.used();
      return outcome;
    },
    /** A preset like this one, with other blocks. Returns its id. */
    keepAs: async (name: string, like: Work, board: string[]): Promise<string | null> => {
      const { blocks, works: fitted } = fromBoard([], board);
      const { icon, color, instructions, model, effort, knowledge, servers, skills, starters, layout } = like;
      return (await create({
        name, icon, color, instructions, model, effort, knowledge, servers, skills, starters, layout,
        blocks, works: fitted,
      }))?.id ?? null;
    },
    /** Adds the work of a file that was looked at. */
    take: async (text: string): Promise<string> => {
      const { works: all, id } = await api.importWork(text);
      setSaved(all);
      return id;
    },
    remove: async (id: string) => {
      if (id === editor.id) editor.discard();
      try { take(await api.deleteWork(id)); } catch (error) { onError(error); }
    },
  };
}
export type Works = ReturnType<typeof useWorks>;

/** The works, for what stands deep inside a conversation. `begin` puts a new one together from what it is to do;
    a phone has no room for that. */
export type WorksInside = Pick<Works, "find" | "save"> & { begin?: (wish: string) => Promise<void>;
  mentions?: MentionSources;
  /** Opens the editor of a preset; a phone has none. */
  edit?: (id: string) => void;
  openSession?: (sessionId: string) => Promise<void>;
  /** Whether the board of the open conversation is open, and the way to open it. */
  board?: [boolean, (open: boolean) => void] };
export const WorksContext = createContext<WorksInside | null>(null);

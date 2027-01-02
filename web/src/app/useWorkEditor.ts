import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { confirmDialog } from "../components/ui/dialogs";
import { useT } from "../i18n";
import type { SettingScope, Work, WorkPatch } from "../types";

/** What new conversations use unless another is picked. Its blocks are a setting, its instructions a file. */
export const DEFAULT_WORK = "wright";
/** One that is being made. No saved work can have this id. */
export const NEW_WORK = "(new)";

const FIELDS = [
  "name", "description", "icon", "color", "instructions", "model", "effort", "blocks", "works",
  "knowledge", "servers", "skills", "starters", "layout",
] as const satisfies ReadonlyArray<keyof WorkPatch>;

/** Where the blocks of the default are kept, which are a setting. */
export type Place = { projectId: string | null; scope: SettingScope };
type Edited = { before: Work; now: Work; place?: Place };

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** What is different, to save no more than that. */
export function changedFields(before: Work, now: Work): WorkPatch {
  return Object.fromEntries(FIELDS.filter((key) => !same(before[key], now[key])).map((key) => [key, now[key]]));
}

export const blank = (name: string): Work => ({
  id: NEW_WORK, name, description: "", icon: "cube", color: "gray", instructions: "", instruction_tokens: 0, model: "",
  effort: "", blocks: ["instructions"], works: [], knowledge: [], servers: [], skills: [], mention_tokens: 0, builtin: false,
  changed: false, starters: [],
});

/** What the server needs to know of it before it is saved. A new one always goes with its name. */
const unsavedFields = ({ before, now }: Edited): WorkPatch => ({
  ...(now.id === NEW_WORK ? { name: now.name } : {}), ...changedFields(before, now),
});

const PREVIEW_MS = 300;

/** The work on the workbench. Changes stay here until they are saved, and leaving asks about them. */
export function useWorkEditor({ find, save, create, onError }: {
  find: (id: string) => Work | undefined;
  save: (id: string, values: WorkPatch) => Promise<boolean>;
  create: (values: WorkPatch) => Promise<Work | null>;
  onError: (error: unknown) => void;
}) {
  const tr = useT();
  const [id, setId] = useState(DEFAULT_WORK);
  /** Counts the works that were opened, so that saving a new one is no other visit. */
  const [visit, setVisit] = useState(0);
  const [edited, setEdited] = useState<Edited | null>(null);
  const [saving, setSaving] = useState(false);
  // What was just typed counts, also where the page is not drawn again yet.
  const latest = useRef<Edited | null>(null);
  const open = useRef(DEFAULT_WORK);

  const put = useCallback((next: Edited | null) => { latest.current = next; setEdited(next); }, []);
  const saved = (of: string) => of === NEW_WORK ? blank(tr("web.work.untitled")) : find(of) ?? find(DEFAULT_WORK);
  const work = edited?.now ?? saved(id) ?? blank("");
  const values = edited && changedFields(edited.before, edited.now);
  const dirty = values !== null && Object.keys(values).length > 0;

  /** False when it is no longer the one on the workbench. */
  const change = (of: string, patch: WorkPatch, place?: Place): boolean => {
    if (of !== open.current) return false;
    const before = latest.current?.before ?? saved(of);
    if (!before) return false;
    put({ before, now: { ...before, ...latest.current?.now, ...patch }, place: place ?? latest.current?.place });
    return true;
  };
  const show = (next: string) => {
    open.current = next;
    setId(next);
    setVisit((count) => count + 1);
    put(null);
  };

  // What it weighs is counted where the tokens are.
  const now = edited?.now;
  const weight = now && JSON.stringify([now.id, now.name, now.instructions, now.blocks, now.works]);
  useEffect(() => {
    if (!weight) return undefined;
    let current = true;
    const timer = window.setTimeout(() => {
      const asked = latest.current;
      if (!asked) return;
      api.previewWork(asked.now.id, unsavedFields(asked)).then((seen) => {
        const { current: still } = latest;
        if (!current || still?.now.id !== asked.now.id) return;
        const { instruction_tokens, mention_tokens } = seen;
        put({ ...still, now: { ...still.now, instruction_tokens, mention_tokens } });
      }, () => undefined);
    }, PREVIEW_MS);
    return () => { current = false; window.clearTimeout(timer); };
  }, [weight, put]);
  useEffect(() => {
    if (!dirty) return undefined;
    const ask = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [dirty]);

  /** The id it is saved under, or null when it could not be. */
  const store = async (): Promise<string | null> => {
    const asked = latest.current;
    const patch = asked ? changedFields(asked.before, asked.now) : {};
    const of = open.current;
    if (of !== NEW_WORK && !Object.keys(patch).length) return of;
    setSaving(true);
    try {
      let made = of;
      if (of === DEFAULT_WORK) {
        if ("instructions" in patch && !await save(of, { instructions: patch.instructions })) return null;
        if ("blocks" in patch) {
          await api.chooseBlocks(asked?.place?.projectId ?? null, asked?.place?.scope ?? "user", asked?.now.blocks ?? null);
        }
      } else if (of === NEW_WORK) {
        const added = await create({ ...changedFields(blank(""), asked?.now ?? work), blocks: asked?.now.blocks ?? work.blocks });
        if (!added) return null;
        made = added.id;
      } else if (!await save(of, patch)) return null;
      // What was changed while it was being saved is still to be saved.
      const rest = latest.current;
      const later = asked && rest && !same(asked.now, rest.now) ? changedFields(asked.now, rest.now) : {};
      if (open.current !== of) return made;
      open.current = made;
      setId(made);
      put(asked && rest && Object.keys(later).length
        ? { ...rest, before: { ...asked.now, id: made }, now: { ...rest.now, id: made } } : null);
      return made;
    } catch (error) { onError(error); return null; } finally { setSaving(false); }
  };
  const unsaved = () => {
    const { current } = latest;
    return Boolean(current && Object.keys(changedFields(current.before, current.now)).length);
  };
  /** Asks what is to become of the changes. False: stay with them. */
  const leave = async (): Promise<boolean> => {
    if (!unsaved()) return true;
    let dropped = false;
    const name = latest.current?.now.name ?? "";
    const yes = await confirmDialog({
      title: tr("web.work.leave_title", { name }), confirmLabel: tr("web.work.save"),
      other: { label: tr("web.work.leave_drop"), onSelect: () => { dropped = true; } },
      cancelLabel: tr("web.work.leave_stay"),
    });
    if (yes) return await store() !== null;
    if (dropped) put(null);
    return dropped;
  };
  return {
    id, visit, work, dirty, saving, isNew: id === NEW_WORK, change, store, leave, show,
    /** What is changed and not saved; null when nothing is, except of one that is nowhere yet. */
    unsaved: dirty || id === NEW_WORK ? unsavedFields(edited ?? { before: work, now: work }) : null,
    discard: () => put(null),
  };
}
export type WorkEditor = ReturnType<typeof useWorkEditor>;

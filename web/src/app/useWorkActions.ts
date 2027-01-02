import { createElement, useEffect, useEffectEvent, useRef, useState } from "react";
import { api } from "../api";
import { confirmDialog } from "../components/ui/dialogs";
import { SharedWorkView } from "../components/works/SharedWorkView";
import { useT } from "../i18n";
import { onPhone } from "../transport";
import type { SessionSummary } from "../types";
import type { Place } from "../components/panels/settings/entries";
import type { WorkChoices } from "../components/works/WorkChoice";
import type { DraftPolicy } from "./useDrafts";
import type { Mix } from "./useMixes";
import { blank, DEFAULT_WORK, NEW_WORK } from "./useWorkEditor";
import type { Works, WorksInside } from "./useWorks";

/** What the works in the settings and on the front page do. */
export function useWorkActions({
  works, sessions = [], projectKey, model, page, clearChoices, start, show, onError, openSection,
}: {
  works: Works;
  sessions?: SessionSummary[];
  projectKey: () => string;
  /** What new conversations answer with, which also puts a new preset together. */
  model: string;
  page: string | null;
  /** What was picked in the composer was for the work before. */
  clearChoices: (body: Partial<DraftPolicy>) => void;
  start: () => void;
  show: (page: "works" | "workbench") => void;
  onError: (error: unknown) => void;
  openSection: (section: Place) => void;
}) {
  const tr = useT();
  const board = useState(false);
  useLeaveWorkbench(page === "workbench", works.editor.leave, () => show("workbench"));
  const take = (id: string) => {
    if (id !== works.current.id) clearChoices({ model: undefined, effort: undefined });
    works.choose(id);
  };
  const onStart = (id: string) => { take(id); start(); };
  /** The next conversation is with Wright itself again. */
  const reset = () => take(DEFAULT_WORK);
  const onManage = () => show("works");
  const { mixes } = works;
  const onMix = (next: Mix | null) => { if (next) take(next.work); mixes.choose(next); };
  const { mix, recent } = mixes;
  const choices: WorkChoices = { works: works.works, mix, recent, onPick: take, onMix, onManage };
  const inside: WorksInside = {
    find: works.find, save: works.save, board, mentions: { works: works.works, sessions, current: works.current.id },
  };
  // Putting a preset together needs room, and changes what runs on the computer.
  if (onPhone()) return { choices, inside, onStart, reset, onManage };
  choices.openSection = openSection;
  const { editor } = works;
  const open = async (id: string) => {
    if (!await editor.leave()) return false;
    editor.show(id);
    show("workbench");
    return true;
  };
  const onEdit = (id: string) => {
    if (id === editor.id) show("workbench"); else void open(id);
  };
  inside.edit = onEdit;
  choices.onSave = (name, like, blocks) => works.keepAs(name, like, blocks);
  const onNew = () => { works.drafts.forget(NEW_WORK); onEdit(NEW_WORK); };
  /** One that was asked for in a conversation, put together at once. */
  inside.begin = async (wish: string) => {
    if (!await open(NEW_WORK)) return;
    works.drafts.forget(NEW_WORK);
    if (!wish) return;
    editor.change(NEW_WORK, { instructions: wish });
    await works.drafts.make(blank(tr("web.work.untitled")), wish, projectKey() || null, model);
  };
  const onImport = async (file: File) => {
    try {
      const text = await file.text();
      const shared = await api.readSharedWork(text);
      const title = tr("web.work.import_title", { name: shared.work.name });
      const body = createElement(SharedWorkView, { shared });
      if (await confirmDialog({ title, body, confirmLabel: tr("web.work.import_add") })) onEdit(await works.take(text));
    } catch (error) { onError(error); }
  };
  return { choices, inside, onStart, reset, onManage, onEdit, onNew, onImport };
}

/** Whatever led away from the workbench, what is not saved there is asked about; to stay is to go back to it. */
function useLeaveWorkbench(shown: boolean, leave: () => Promise<boolean>, back: () => void) {
  const before = useRef(shown);
  const left = useEffectEvent(() => { void leave().then((gone) => { if (!gone) back(); }); });
  useEffect(() => {
    if (before.current && !shown) left();
    before.current = shown;
  }, [shown]);
}

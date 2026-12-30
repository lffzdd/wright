import { createElement, useEffect, useEffectEvent, useRef } from "react";
import { api } from "../api";
import { confirmDialog } from "../components/ui/dialogs";
import { SharedWorkView } from "../components/works/SharedWorkView";
import { useT } from "../i18n";
import { onPhone } from "../transport";
import type { DraftPolicy } from "./useDrafts";
import { DEFAULT_WORK, NEW_WORK } from "./useWorkEditor";
import type { Works } from "./useWorks";

/** What the works in the settings and on the front page do. */
export function useWorkActions({ works, page, clearChoices, start, show, onError }: {
  works: Works;
  page: string | null;
  /** What was picked in the composer was for the work before. */
  clearChoices: (body: Partial<DraftPolicy>) => void;
  start: () => void;
  show: (page: "works" | "workbench") => void;
  onError: (error: unknown) => void;
}) {
  const tr = useT();
  useLeaveWorkbench(page === "workbench", works.editor.leave, () => show("workbench"));
  const take = (id: string) => {
    if (id === works.current.id) return;
    clearChoices({ model: undefined, effort: undefined });
    works.choose(id);
  };
  const onStart = (id: string) => { take(id); start(); };
  /** The next conversation is with Wright itself again. */
  const reset = () => take(DEFAULT_WORK);
  const onManage = () => show("works");
  // Putting one together needs room, and changes what runs on the computer.
  const choices = { works: works.works, onPick: take, onManage };
  if (onPhone()) return { choices, onStart, reset, onManage };
  const { editor } = works;
  const onEdit = (id: string) => {
    if (id === editor.id) { show("workbench"); return; }
    void editor.leave().then((left) => { if (left) { editor.show(id); show("workbench"); } });
  };
  const onNew = () => { works.drafts.forget(NEW_WORK); onEdit(NEW_WORK); };
  const onImport = async (file: File) => {
    try {
      const text = await file.text();
      const shared = await api.readSharedWork(text);
      const title = tr("web.work.import_title", { name: shared.work.name });
      const body = createElement(SharedWorkView, { shared });
      if (await confirmDialog({ title, body, confirmLabel: tr("web.work.import_add") })) onEdit(await works.take(text));
    } catch (error) { onError(error); }
  };
  return { choices, onStart, reset, onManage, onEdit, onNew, onImport };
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

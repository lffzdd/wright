import { createElement } from "react";
import { api } from "../api";
import { confirmDialog } from "../components/ui/dialogs";
import { SharedWorkView } from "../components/works/SharedWorkView";
import { useT } from "../i18n";
import { onPhone } from "../transport";
import type { DraftPolicy } from "./useDrafts";
import { DEFAULT_WORK, type Works } from "./useWorks";

/** What the works in the settings and on the front page do. */
export function useWorkActions({ works, clearChoices, start, show, onError }: {
  works: Works;
  /** What was picked in the composer was for the work before. */
  clearChoices: (body: Partial<DraftPolicy>) => void;
  start: () => void;
  show: (page: "works" | "workbench") => void;
  onError: (error: unknown) => void;
}) {
  const tr = useT();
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
  if (onPhone()) return { onStart, reset, onManage };
  const onEdit = (id: string) => { works.edit(id); show("workbench"); };
  const onNew = () => {
    const name = tr("web.work.untitled");
    // One that was begun and left empty is taken up again.
    const empty = works.works.find((work) => work.name === name && !work.instructions && !work.blocks?.length);
    if (empty) { onEdit(empty.id); return; }
    void works.create({ name, blocks: [] }).then((work) => { if (work) onEdit(work.id); });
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
  return { onStart, reset, onManage, onEdit, onNew, onImport };
}

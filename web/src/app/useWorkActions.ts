import { createElement } from "react";
import { api } from "../api";
import { confirmDialog } from "../components/ui/dialogs";
import { SharedWorkView } from "../components/works/SharedWorkView";
import { WorkPicker } from "../components/works/WorkPicker";
import type { RecentSource } from "../components/works/WorkRecent";
import { useT } from "../i18n";
import { onPhone } from "../transport";
import type { DraftPolicy } from "./useDrafts";
import type { Works } from "./useWorks";

/** Who an empty conversation shows; at the very first one, all there are to choose from. */
const frontOf = (works: Works, onStart: (id: string) => void, onNew?: () => void, onEditWork?: () => void) => (
  (recent: RecentSource, onError: (error: unknown) => void) => ({
    work: works.current, onEditWork, recent, onError,
    picker: works.first && !recent.sessions.length
      ? createElement(WorkPicker, { works: works.works, onStart, onNew }) : undefined,
  }));

/** What the works in the sidebar and on the front page do. */
export function useWorkActions({ works, clearChoices, start, showWorkbench, onError }: {
  works: Works;
  /** What was picked in the composer was for the work before. */
  clearChoices: (body: Partial<DraftPolicy>) => void;
  start: () => void;
  showWorkbench: () => void;
  onError: (error: unknown) => void;
}) {
  const tr = useT();
  const onStart = (id: string) => {
    if (id !== works.current.id) clearChoices({ model: undefined, effort: undefined, blocks: undefined });
    works.choose(id);
    start();
  };
  // Putting one together needs room, and changes what runs on the computer.
  if (onPhone()) return { onStart, onEdit: undefined, onEditCurrent: undefined, front: frontOf(works, onStart) };
  const onEdit = (id: string) => { works.edit(id); showWorkbench(); };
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
  const onEditCurrent = () => onEdit(works.current.id);
  return { onStart, onEdit, onNew, onImport, onEditCurrent, front: frontOf(works, onStart, onNew, onEditCurrent) };
}

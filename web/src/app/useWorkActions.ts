import { useT } from "../i18n";
import { onPhone } from "../transport";
import type { DraftPolicy } from "./useDrafts";
import type { Works } from "./useWorks";

/** What the works in the sidebar and on the front page do. */
export function useWorkActions({ works, clearChoices, start, showWorkbench }: {
  works: Works;
  /** What was picked in the composer was for the work before. */
  clearChoices: (body: Partial<DraftPolicy>) => void;
  start: () => void;
  showWorkbench: () => void;
}) {
  const tr = useT();
  const onStart = (id: string) => {
    if (id !== works.current.id) clearChoices({ model: undefined, effort: undefined, blocks: undefined });
    works.choose(id);
    start();
  };
  // Putting one together needs room, and changes what runs on the computer.
  if (onPhone()) return { onStart };
  const onEdit = (id: string) => { works.edit(id); showWorkbench(); };
  const onNew = () => {
    const name = tr("web.work.untitled");
    // One that was begun and left empty is taken up again.
    const empty = works.works.find((work) => work.name === name && !work.instructions && !work.blocks?.length);
    if (empty) { onEdit(empty.id); return; }
    void works.create({ name, blocks: [] }).then((work) => { if (work) onEdit(work.id); });
  };
  return { onStart, onEdit, onNew, onEditCurrent: () => onEdit(works.current.id) };
}

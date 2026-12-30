import type { ReactNode } from "react";
import { DEFAULT_WORK } from "../../app/useWorkEditor";
import type { Work } from "../../types";
import { BlockIcon } from "../panels/settings/blocks/BlockIcon";
import type { Entry, SectionContext } from "../panels/settings/entries";
import { Icon } from "../ui/Icon";
import { WorkIcon } from "./WorkIcon";

/** The works, and what can be done with them. */
export type WorksHost = {
  works: Work[];
  /** Opens the page with all of them. */
  onManage: () => void;
  onStart: (id: string) => void;
  /** Missing where nothing can be put together, such as on a phone. */
  onEdit?: (id: string) => void;
  onNew?: () => void;
  onImport?: (file: File) => Promise<void>;
};

/** What a search in the settings finds. It is changed in one place only, so each of these leads there. */
export function worksEntries({ tr, works, blocks, searching }: SectionContext): Entry[] {
  if (!searching || !works?.onEdit) return [];
  const { onEdit } = works;
  const entry = (id: string, terms: string, work: string, icon: ReactNode, name: string, about: string): Entry => ({
    id, terms, node: <button type="button" className="work-found" onClick={() => onEdit(work)}>
      {icon}<span><b>{name}</b><small>{about}</small></span><Icon name="external" size={13} /></button>,
  });
  return [
    ...works.works.map((work) => entry(`work-${work.id}`, `${tr("web.works")} ${work.name} ${work.description}`, work.id,
      <WorkIcon work={work} size="medium" />, work.name, work.description)),
    ...(blocks.view?.blocks ?? []).map(({ id, group }) => {
      const [name, hint] = [tr(`web.block.${id}`), tr(`web.block.${id}.hint`)];
      return entry(`block-${id}`, `${tr("web.works.blocks")} ${name} ${hint}`, DEFAULT_WORK,
        <span className="block-tile" data-group={group}><BlockIcon id={id} size={17} /></span>, name, hint);
    }),
  ];
}

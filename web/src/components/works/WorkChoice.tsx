import { CaretDown } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { MenuButton, type MenuEntry } from "../ui/Menu";
import { WorkIcon } from "./WorkIcon";

export type WorkChoices = { works: Work[]; onPick: (id: string) => void; onManage: () => void };

/** What a new conversation starts with: the default, unless another preset is picked. */
export function WorkChoice({ work, works, onPick, onManage }: WorkChoices & { work: Work }) {
  const tr = useT();
  const items: MenuEntry[] = [
    ...works.map((item) => ({
      label: item.name, hint: item.description || undefined, icon: <WorkIcon work={item} />,
      checked: item.id === work.id, onSelect: () => onPick(item.id),
    })),
    "separator", { label: tr("web.work.manage"), onSelect: onManage },
  ];
  return <MenuButton className="env-pill" label={tr("web.work.choose")} title={tr("web.work.choose")}
    align="start" wide items={items}>
    <WorkIcon work={work} /><span className="env-pill-text">{work.name}</span><CaretDown size={10} weight="bold" />
  </MenuButton>;
}

import { useEffect, useRef } from "react";
import { useT } from "../../../../i18n";
import type { BlocksView } from "../../../../types";
import { MenuButton, type MenuEntry } from "../../../ui/Menu";
import { Select } from "../../../ui/Select";
import { useBrickWords } from "../../../works/workBricks";
import { alone, columnsOf, isGroup, joined, placeOf, type Columns } from "./layout";
import { useGroupName } from "./useGroupName";

/** The group of a block, for whoever does not drag. */
export function GroupChoice({ id, view, onArrange }: {
  id: string; view: BlocksView; onArrange: (columns: Columns) => void;
}) {
  const tr = useT();
  const named = useGroupName();
  const words = useBrickWords();
  const columns = columnsOf(view);
  const own = placeOf(columns, id);
  const inGroup = own !== undefined && isGroup(own);
  const row = useRef<HTMLDivElement>(null);
  // The button that made the group goes away, and would take the keyboard with it.
  useEffect(() => {
    if (inGroup && document.activeElement === document.body) {
      row.current?.querySelector<HTMLElement>(".field-select")?.focus();
    }
  }, [inGroup]);
  const groups = columns.flat().filter(isGroup);
  const single = columns.flat().filter((place) => !isGroup(place) && place !== own).map(({ blocks }) => blocks[0]);
  const none = tr("web.blocks.pack.alone");
  const items: MenuEntry[] = [
    { label: none, checked: !inGroup, onSelect: () => { if (inGroup) onArrange(alone(columns, id)); } },
    ...groups.map((group) => ({
      label: named(group), checked: group === own,
      onSelect: () => { if (group !== own) onArrange(joined(columns, [id], group.blocks[0])); },
    })),
  ];
  const others = single.map((other) => (
    { label: words(other).name, onSelect: () => onArrange(joined(columns, [id], other)) }));
  return <div className="group-choice" ref={row}><span>{tr("web.blocks.pack.of")}</span>
    <div>
      {!inGroup && others.length > 0 && <MenuButton className="text-button" label={tr("web.blocks.pack.with")}
        items={others}>{tr("web.blocks.pack.with")}</MenuButton>}
      <Select className="field-select" align="end" ariaLabel={tr("web.blocks.pack.of")}
        value={inGroup ? named(own) : none} menuItems={items} onChange={() => undefined} />
    </div></div>;
}

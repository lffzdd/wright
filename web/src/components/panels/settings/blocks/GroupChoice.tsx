import { useT } from "../../../../i18n";
import type { BlocksView } from "../../../../types";
import type { MenuEntry } from "../../../ui/Menu";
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
  const groups = columns.flat().filter(isGroup);
  const single = columns.flat().filter((place) => !isGroup(place) && place !== own).map(({ blocks }) => blocks[0]);
  const none = tr("web.blocks.pack.alone");
  const items: MenuEntry[] = [
    { label: none, checked: !inGroup, onSelect: () => { if (inGroup) onArrange(alone(columns, id)); } },
    ...groups.map((group) => ({
      label: named(group), checked: group === own,
      onSelect: () => { if (group !== own) onArrange(joined(columns, [id], group.blocks[0])); },
    })),
    ...(single.length ? [{ section: tr("web.blocks.pack.with") }] : []),
    ...single.map((other) => ({ label: words(other).name, onSelect: () => onArrange(joined(columns, [id], other)) })),
  ];
  return <div className="group-choice"><span>{tr("web.blocks.pack.of")}</span>
    <Select ariaLabel={tr("web.blocks.pack.of")} value={inGroup ? named(own) : none} menuItems={items}
      onChange={() => undefined} /></div>;
}

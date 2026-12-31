import { Fragment, useState, type KeyboardEvent } from "react";
import { shortTokens } from "../../../../blocks";
import { useT } from "../../../../i18n";
import type { BlockPlace, BlockView } from "../../../../types";
import { Switch } from "../../capability";
import type { Bench } from "./bench";
import { BlockRow } from "./BlockRow";
import { alone, takesPlace, type Area } from "./layout";
import { givenName, useGroupName } from "./useGroupName";

const NAME_LENGTH = 40;

/** Blocks in one frame, with a name above. In the upper area those that are off keep an empty place. */
export function GroupFrame({ place, area, bench }: { place: BlockPlace; area: Area; bench: Bench }) {
  const { view, drag, disabled, columns } = bench;
  const tr = useT();
  const name = useGroupName()(place);
  const rows = place.blocks.flatMap((id) => view.blocks.find((block) => block.id === id) ?? []);
  const isOn = ({ id }: BlockView) => view.on.includes(id);
  const running = rows.filter(isOn);
  const counted = area === "board" ? running : rows;
  const ready = rows.filter(({ needs }) => !needs).map(({ id }) => id);
  const hand = { kind: "group" as const, ids: place.blocks, from: area };
  const spot = drag?.spot;
  const comes = Boolean(spot?.into && place.blocks.includes(spot.into));
  // One of its own that is put on again comes back in here.
  const returns = drag?.kind === "member" && spot?.area === area && !spot.into && place.blocks.includes(drag.ids[0]);
  const away = drag?.kind === "group" && drag.ids[0] === place.blocks[0];
  const slot = comes && <div className="brick-slot" aria-hidden="true" />;
  const state = `${comes || returns ? " joining" : ""}${away ? " away" : ""}`;
  return <section className={`group-frame${state}`} aria-label={name} data-holds={place.blocks.join(" ")} data-frame="">
    <header className={disabled ? undefined : "loose"}
      onPointerDown={(event) => { if (!disabled && event.pointerType !== "touch") bench.grab(hand, event); }}>
      <GroupTitle key={name} name={name}
        onRename={(next) => bench.arrange(columns.map((places) => places.map(
          (item) => item === place ? { ...item, name: next } : item)))}
        onSplit={() => bench.arrange(place.blocks.slice(1).reverse().reduce(alone, columns))} />
      <span className="group-count" data-tip={tr("web.blocks.pack.count", { on: running.length, all: rows.length })}>
        {running.length}/{rows.length}</span>
      <span className="block-cost">{shortTokens(counted.reduce((sum, { tokens }) => sum + tokens, 0))}</span>
      <div className="block-side" onPointerDown={(event) => event.stopPropagation()}>
        <Switch compact label={name} checked={area === "board"} disabled={disabled || !ready.length}
          onChange={(on) => bench.toggle(on ? ready : place.blocks, on)} /></div>
    </header>
    {rows.map((block) => <Fragment key={block.id}>
      {spot?.before === block.id && slot}
      <BlockRow block={block} on={isOn(block)} bench={bench}
        hand={area === "tray" || isOn(block) ? { kind: "inside", ids: [block.id], from: area } : undefined} />
    </Fragment>)}
    {spot && drag && takesPlace(drag, spot) && !place.blocks.includes(spot.before ?? "") && slot}
  </section>;
}

/** The name, which a click makes editable. */
function GroupTitle({ name, onRename, onSplit }: {
  name: string; onRename: (name: string) => void;
  /** Every block on its own again. */
  onSplit: () => void;
}) {
  const tr = useT();
  const [editing, setEditing] = useState(false);
  if (!editing) {
    return <button type="button" className="group-name" data-tip={tr("web.blocks.pack.rename")}
      onClick={() => setEditing(true)}>{name}</button>;
  }
  const keys = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Escape") event.currentTarget.value = name;
    else if (event.key !== "Enter") return;
    event.stopPropagation();
    event.currentTarget.blur();
  };
  return <span className="group-edit" onPointerDown={(event) => event.stopPropagation()}>
    <input autoFocus defaultValue={name} maxLength={NAME_LENGTH} aria-label={tr("web.blocks.pack.name")}
      onKeyDown={keys} onFocus={({ currentTarget }) => currentTarget.select()}
      onBlur={({ currentTarget }) => {
        setEditing(false);
        if (currentTarget.value !== name) onRename(givenName(currentTarget.value));
      }} />
    <button type="button" className="text-button" onPointerDown={(event) => event.preventDefault()}
      onClick={onSplit}>{tr("web.blocks.pack.split")}</button>
  </span>;
}

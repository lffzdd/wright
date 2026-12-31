import { shortTokens } from "../../../../blocks";
import { useT } from "../../../../i18n";
import type { BlockPlace } from "../../../../types";
import type { Bench } from "./bench";
import { BlockRow } from "./BlockRow";
import { useGroupName } from "./useGroupName";

/** A group on the board: which of it is on, and which is not. It is changed below; here it can only be taken off. */
export function BoardFrame({ place, bench }: { place: BlockPlace; bench: Bench }) {
  const { view, drag, disabled } = bench;
  const tr = useT();
  const name = useGroupName()(place);
  const rows = place.blocks.flatMap((id) => view.blocks.find((block) => block.id === id) ?? []);
  const running = rows.filter(({ id }) => view.on.includes(id));
  const away = drag?.kind === "group" && drag.from === "board" && drag.ids[0] === place.blocks[0];
  return <section className={`group-frame${away ? " away" : ""}`} aria-label={name}>
    <header className={disabled ? undefined : "loose"} onPointerDown={(event) => {
      if (!disabled && event.pointerType !== "touch") bench.grab({ kind: "group", ids: place.blocks, from: "board" }, event);
    }}>
      <span className="group-name">{name}</span>
      <span className="group-count" data-tip={tr("web.blocks.pack.count", { on: running.length, all: rows.length })}>
        {running.length}/{rows.length}</span>
      <span className="block-cost">{shortTokens(running.reduce((sum, { tokens }) => sum + tokens, 0))}</span>
    </header>
    {rows.map((block) => <BlockRow key={block.id} block={block} bench={bench}
      hand={{ kind: "inside", ids: [block.id], from: "board" }} />)}
  </section>;
}

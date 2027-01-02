import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useT } from "../../../../i18n";
import { withSearch } from "../../../../blocks";
import type { BlockView } from "../../../../types";
import { isWork } from "../../../works/workBricks";
import type { Place } from "../entries";
import type { Bench } from "./bench";
import { BlockArea } from "./BlockArea";
import { BlockChoice, BlockDrawer } from "./BlockDrawer";
import { BlockRow, LockedRow } from "./BlockRow";
import { BlocksTotal } from "./BlocksTotal";
import { BrickGhost } from "./BrickGhost";
import { columnsOf, dropped, type Area, type Hand, type Spot } from "./layout";
import { UsageBar } from "./UsageBar";
import type { BlocksState } from "./useBlocks";
import { useBrickDrag, type Drag } from "./useBrickDrag";

type SectionProps = { blocks: BlocksState; openSection: (section: Place) => void };

/** How long the drop of a block shows. */
const LANDING_MS = 260;

/** What the upper part is, or what letting go does while something is in the hand. */
function boardTitle(drag: Drag | null, rises: boolean) {
  if (rises) return "web.blocks.drop_on";
  if (drag?.from === "board" && drag.spot?.area === "tray") return "web.blocks.drop_off";
  return "web.blocks.board";
}

/** What is on, and below it every block, to switch. Dragging arranges both; a switch never moves a block. */
export function BlocksSection({ blocks, openSection, head, instructions }: SectionProps & {
  /** Beside the built-in rules. */
  head?: ReactNode;
  /** What the block with the instructions opens, where they are written. */
  instructions?: (drawer: { onClose: () => void; choice: ReactNode }) => ReactNode;
}) {
  const tr = useT();
  const root = useRef<HTMLDivElement>(null);
  /** The block under the pointer: lit up in the bar and where it stands. */
  const [pointed, setPointed] = useState("");
  const [fresh, setFresh] = useState<string[]>([]);
  const [opened, setOpened] = useState("");
  useEffect(() => {
    if (!fresh.length) return undefined;
    const timer = window.setTimeout(() => setFresh([]), LANDING_MS);
    return () => window.clearTimeout(timer);
  }, [fresh]);
  const { view } = blocks;
  const on = view?.on ?? [];
  const columns = view ? columnsOf(view) : [];
  const ready = view?.blocks.filter(({ needs }) => !needs).map(({ id }) => id) ?? [];
  const after = (hand: Hand, spot: Spot) => dropped({ on, columns }, hand, spot, ready);
  const { drag, begin } = useBrickDrag(root, (hand, spot) => {
    const next = after(hand, spot);
    if (spot.area === "board" || hand.from === "tray") setFresh(hand.ids);
    if (next.on !== on) void blocks.choose(next.on);
    if (JSON.stringify(next.columns) !== JSON.stringify(columns)) void blocks.arrange(next.columns);
  });
  if (!view) {
    return <p className="hint settings-gated" role={blocks.error ? "alert" : "status"}>
      {blocks.error || tr("web.panel.loading")}</p>;
  }

  const disabled = Boolean(view.locked);
  const toggle = (ids: string[], add: boolean) => {
    if (add) setFresh(ids);
    const rest = on.filter((id) => !ids.includes(id));
    void blocks.choose(add ? [...rest, ...ids] : rest);
  };
  // What the hand only passes over stays as it is.
  const lit = drag ? "" : pointed || opened;
  const rises = drag?.from === "tray" && drag.ids.some((id) => ready.includes(id) && !on.includes(id));
  // The sums are of any set, so they take the view as it came.
  const shown = { ...view, blocks: withSearch(view) };
  const bench: Bench = {
    blocks, view: shown, columns, disabled, lit, fresh, drag, rises, toggle, openSection,
    open: setOpened, point: setPointed, grab: begin, arrange: (next) => { void blocks.arrange(next); },
  };
  const next = drag?.spot ? after(drag, drag.spot).on : on;
  const works = view.blocks.filter(({ id }) => isWork(id));
  const work = (from: Area) => (block: BlockView) => <BlockRow key={block.id} block={block}
    hand={{ kind: "work", ids: [block.id], from }} bench={bench} />;
  const close = () => setOpened("");
  const single = (id: string, add: boolean) => toggle([id], add);
  // Where the instructions can be written, their block opens that instead of its details.
  const writing = opened === "instructions" && instructions;
  return <div className="blocks" ref={root}>
    <div className="blocks-top">
      {/* It stays in sight, so a block can be taken up from far below. */}
      <div className={`blocks-weight${drag?.from === "tray" && drag.spot?.area === "board" ? " over" : ""}`}
        data-area="board">
        <BlocksTotal view={view} next={next} />
        <UsageBar view={view} next={next} lit={lit} onOpen={setOpened} onPoint={setPointed} />
      </div>
      <h2 className="blocks-loose">{tr(boardTitle(drag, rises))}</h2>
      <BlockArea area="board" label={tr("web.blocks.board")} bench={bench}>
        <div className="block-fixed">
          <LockedRow tokens={view.basic.tokens} lit={lit === "basic"} onOpen={() => setOpened("basic")} />
          {head}
          {works.filter(({ id }) => on.includes(id)).map(work("board"))}
        </div>
      </BlockArea>
    </div>
    <div className="blocks-legend hint">
      {disabled ? <span>{tr("web.blocks.locked", { name: view.locked ?? "" })}</span>
        : <span className="for-mouse">{tr("web.blocks.how")}</span>}
    </div>
    <div className="blocks-head"><h2 className="blocks-loose">{tr("web.blocks.tray")}</h2>
      {view.own_layout && <button type="button" className="text-button" data-tip={tr("web.blocks.pack.reset_tip")}
        onClick={() => { void blocks.arrange(null); }}>{tr("web.blocks.pack.reset")}</button>}
    </div>
    <BlockArea area="tray" label={tr("web.blocks.tray")} bench={bench} />
    {works.length > 0 && <>
      <h2 className="blocks-loose">{tr("web.work.others")}</h2>
      <div className="block-fixed">{works.map(work("tray"))}</div></>}
    {drag && createPortal(<BrickGhost drag={drag} columns={columns}
      kind={view.blocks.find(({ id }) => id === drag.ids[0])?.group} />, document.body)}
    {writing && writing({
      onClose: close,
      choice: <BlockChoice id={opened} on={on.includes(opened)} disabled={disabled} onToggle={single} />,
    })}
    {opened && !writing && <BlockDrawer id={opened} blocks={{ ...blocks, view: shown }} on={on.includes(opened)}
      disabled={disabled} onToggle={single} onClose={close} openSection={openSection} />}
  </div>;
}

import { useEffect, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { scrollBehavior } from "../../../../app/browser";
import { fixedTokens, LOOKUP, shares } from "../../../../blocks";
import { useT } from "../../../../i18n";
import type { BlocksView } from "../../../../types";
import { isWork } from "../../../works/workBricks";
import type { Place } from "../entries";
import { BlockBoard } from "./BlockBoard";
import { BlockCards } from "./BlockCards";
import { BlockChoice, BlockDrawer } from "./BlockDrawer";
import { UsageBar } from "./UsageBar";
import type { BlocksState } from "./useBlocks";
import { dropped, useBrickDrag, type Drag } from "./useBrickDrag";

type SectionProps = { blocks: BlocksState; openSection: (section: Place) => void };

/** How long the drop of a brick shows. */
const LANDING_MS = 260;

/** What is on, on a board, and below it a card for everything there is. A card keeps its place, on or off. */
export function BlocksSection({ blocks, openSection, head, instructions }: SectionProps & {
  /** In front of the bricks. */
  head?: ReactNode;
  /** What the brick with the instructions opens, where they are written. */
  instructions?: (drawer: { onClose: () => void; choice: ReactNode }) => ReactNode;
}) {
  const tr = useT();
  const board = useRef<HTMLDivElement>(null);
  /** Under the pointer, or with its details open: lit up in the bar, on the board and among the cards. */
  const [pointed, setPointed] = useState("");
  const [fresh, setFresh] = useState("");
  const [homing, setHoming] = useState<Drag | null>(null);
  const [opened, setOpened] = useState("");
  useEffect(() => {
    if (!fresh) return undefined;
    const timer = window.setTimeout(() => setFresh(""), LANDING_MS);
    return () => window.clearTimeout(timer);
  }, [fresh]);
  const on = blocks.view?.on ?? [];
  const { drag, begin } = useBrickDrag(board, (done) => {
    const next = dropped(on, done);
    if (done.at !== null) setFresh(done.id);
    else if (scrollBehavior() === "smooth") setHoming(done);
    if (next.join() !== on.join()) void blocks.choose(next);
  });
  const grab = (id: string, event: PointerEvent) => { setHoming(null); begin(id, event); };
  const { view } = blocks;
  if (!view) {
    return <p className="hint settings-gated" role={blocks.error ? "alert" : "status"}>
      {blocks.error || tr("web.panel.loading")}</p>;
  }

  const disabled = Boolean(view.locked);
  const toggle = (id: string, add: boolean) => {
    if (add) setFresh(id);
    void blocks.choose(add ? [...on, id] : on.filter((item) => item !== id));
  };
  const next = drag ? dropped(on, drag) : on;
  const lit = pointed || opened;
  // A brick taken from the board leaves its card as it is until it is off the board.
  const held = homing ?? (drag && (drag.at === null || !on.includes(drag.id)) ? drag : null);
  const others = view.blocks.filter(({ id }) => isWork(id));
  const cards = (shown: BlocksView["blocks"]) => <BlockCards blocks={blocks} view={{ ...view, blocks: shown }} on={on}
    lit={lit} away={held?.id ?? ""} disabled={disabled} onToggle={toggle} onOpen={setOpened} onGrab={grab} openSection={openSection} />;
  const close = () => setOpened("");
  // Where the instructions can be written, their brick opens that instead of its details.
  const writing = opened === "instructions" && instructions;
  return <div className="blocks">
    <div className="blocks-top">
      <div className="blocks-weight">
        <BlocksTotal view={view} next={next} />
        <UsageBar view={view} next={next} lit={lit} onOpen={setOpened} onPoint={setPointed} />
      </div>
      <BlockBoard ref={board} view={view} on={on} drag={drag} homing={homing} lit={lit} fresh={fresh}
        disabled={disabled} head={head} onHome={() => setHoming(null)} onGrab={grab}
        onOpen={setOpened} onRemove={(id) => toggle(id, false)} onPoint={setPointed} />
    </div>
    {disabled
      ? <p className="blocks-legend hint">{tr("web.blocks.locked", { name: view.locked ?? "" })}</p>
      : <p className="blocks-legend hint"><span className="for-mouse">{tr("web.blocks.how")}</span>
        <span className="for-mouse">{tr("web.blocks.order")}</span>
        <span className="for-touch">{tr("web.blocks.how_touch")}</span></p>}
    {cards(view.blocks.filter(({ id }) => !isWork(id)))}
    {others.length > 0 && <>
      <h2 className="blocks-loose">{tr("web.work.others")}</h2>
      {cards(others)}</>}
    {writing && writing({
      onClose: close,
      choice: <BlockChoice id={opened} on={on.includes(opened)} disabled={disabled} onToggle={toggle} />,
    })}
    {opened && !writing && <BlockDrawer id={opened} blocks={blocks} on={on.includes(opened)} disabled={disabled}
      onToggle={toggle} onClose={close} openSection={openSection} />}
  </div>;
}

/** What every request holds with the set as it would be if the brick were let go now. */
function BlocksTotal({ view, next }: { view: BlocksView; next: string[] }) {
  const tr = useT();
  const total = fixedTokens(view, next);
  const difference = total - fixedTokens(view);
  const lookup = (on: string[]) => shares(view, on).some(({ id }) => id === LOOKUP);
  return <div className="blocks-total" aria-live="polite" aria-atomic="true">
    <strong>{tr("web.blocks.total", { count: total.toLocaleString() })}</strong>
    <span>{tr("web.blocks.every_request")}</span>
    {difference !== 0 && <span className="blocks-difference">
      {difference > 0 ? "+" : "−"}{Math.abs(difference).toLocaleString()}
      {lookup(next) !== lookup(view.on) && ` · ${tr("web.blocks.with_lookup", { count: view.lookup.tokens.toLocaleString() })}`}</span>}
  </div>;
}

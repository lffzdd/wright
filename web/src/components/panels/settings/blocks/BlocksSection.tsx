import { useEffect, useRef, useState, type ReactNode } from "react";
import { fixedTokens, LOOKUP, PRESETS, presetBlocks, presetOf, sameSet, savedName, shares } from "../../../../blocks";
import { useT } from "../../../../i18n";
import type { BlocksView } from "../../../../types";
import { promptDialog } from "../../../ui/dialogs";
import { Icon } from "../../../ui/Icon";
import { isWork } from "../../../works/workBricks";
import { MenuButton, type MenuEntry } from "../../../ui/Menu";
import { SegmentedControl } from "../../../ui/SegmentedControl";
import type { Entry, SectionContext, SectionId } from "../entries";
import { BlockBoard } from "./BlockBoard";
import { BlockCards } from "./BlockCards";
import { BlockDrawer } from "./BlockDrawer";
import { UsageBar } from "./UsageBar";
import type { BlocksState } from "./useBlocks";
import { dropped, useBrickDrag } from "./useBrickDrag";

export function blocksEntries(ctx: SectionContext): Entry[] {
  const { tr, blocks, openSection } = ctx;
  const board = { id: "tools.blocks", terms: `${tr("web.settings.section.blocks")} token`,
    node: <BlocksSection blocks={blocks} openSection={openSection} /> };
  if (!ctx.searching) return [board];
  if (!blocks.view) return [];
  return [board, ...blocks.view.blocks.map(({ id }): Entry => ({
    id: `block-${id}`, terms: `${tr(`web.block.${id}`)} ${tr(`web.block.${id}.hint`)}`,
    node: <FoundBlock id={id} blocks={blocks} openSection={openSection} />,
  }))];
}

type SectionProps = { blocks: BlocksState; openSection: (section: SectionId) => void };

/** The card of one block among what a search found. */
function FoundBlock({ id, blocks, openSection }: SectionProps & { id: string }) {
  const [open, setOpen] = useState(false);
  const { view } = blocks;
  if (!view) return null;
  const shared = {
    blocks, openSection, disabled: Boolean(view.locked),
    onToggle: (_: string, add: boolean) => {
      void blocks.choose(add ? [...view.on, id] : view.on.filter((item) => item !== id));
    },
  };
  const only = { ...view, blocks: view.blocks.filter((block) => block.id === id) };
  return <>
    <BlockCards view={only} on={view.on} lit="" onOpen={() => setOpen(true)} onGrab={() => undefined} {...shared} />
    {open && <BlockDrawer id={id} on={view.on.includes(id)} onClose={() => setOpen(false)} {...shared} />}
  </>;
}

/** How long the drop of a brick shows. */
const LANDING_MS = 260;

/** The board with its cards: that of the settings, or of a work, which has bricks of its own in front. */
export function BlocksSection({ blocks, openSection, head, looseOnly = false }: SectionProps & {
  head?: ReactNode;
  /** Only what is not on has a card, so a click on a brick shows its details at once. */
  looseOnly?: boolean;
}) {
  const tr = useT();
  const board = useRef<HTMLDivElement>(null);
  /** Under the pointer, and chosen with a click: both light up in the bar, on the board and among the cards. */
  const [pointed, setPointed] = useState("");
  const [picked, setPicked] = useState("");
  const [fresh, setFresh] = useState("");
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
    if (next.join() !== on.join()) void blocks.choose(next);
  });
  const { view } = blocks;
  useEffect(() => { if (picked) showCard(board.current, picked); }, [picked]);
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
  const lit = pointed || picked;
  const pick = (id: string) => looseOnly ? setOpened(id) : setPicked((before) => (before === id ? "" : id));
  const loose = view.blocks.filter(({ id }) => !on.includes(id));
  const cards = (shown: BlocksView["blocks"]) => <BlockCards blocks={blocks} view={{ ...view, blocks: shown }} on={on}
    lit={lit} disabled={disabled} onToggle={toggle} onOpen={setOpened} onGrab={begin} openSection={openSection} />;
  return <div className="blocks">
    <div className="blocks-top">
      <div className="blocks-weight">
        <BlocksTotal view={view} next={next} />
        <UsageBar view={view} next={next} lit={lit} onPick={pick} onPoint={setPointed} />
      </div>
      <BlockBoard ref={board} view={view} on={on} drag={drag} lit={lit} fresh={fresh} disabled={disabled} head={head}
        onGrab={begin}
        onOpen={setOpened} onPick={pick} onRemove={(id) => toggle(id, false)} onPoint={setPointed} />
    </div>
    {looseOnly && !disabled && <h2 className="blocks-loose">{tr("web.work.loose")}</h2>}
    {!looseOnly && (disabled
      ? <p className="blocks-legend hint">{tr("web.blocks.locked", { name: view.locked ?? "" })}</p>
      : <p className="blocks-legend hint"><span className="for-mouse">{tr("web.blocks.how")}</span>
        <span className="for-mouse">{tr("web.blocks.order")}</span>
        <span className="for-touch">{tr("web.blocks.how_touch")}</span></p>)}
    {cards(looseOnly ? loose.filter(({ id }) => !isWork(id)) : view.blocks)}
    {looseOnly && loose.some(({ id }) => isWork(id)) && <>
      <h2 className="blocks-loose">{tr("web.work.others")}</h2>
      {cards(loose.filter(({ id }) => isWork(id)))}</>}
    {opened && <BlockDrawer id={opened} blocks={blocks} on={on.includes(opened)} disabled={disabled} onToggle={toggle}
      onClose={() => setOpened("")} openSection={openSection}
      note={looseOnly ? tr("web.work.tools_everywhere") : undefined} />}
  </div>;
}

/** Brings the card of a block into view, unless it is; what is pinned at the top covers some of the page. */
function showCard(board: HTMLElement | null, id: string) {
  const card = document.getElementById(`block-card-${id}`);
  const page = card?.closest(".set-body");
  if (!card || !page || !board) return;
  const { top, bottom } = card.getBoundingClientRect();
  const free = Math.max(page.getBoundingClientRect().top, board.getBoundingClientRect().bottom);
  if (top < free || bottom > page.getBoundingClientRect().bottom) card.scrollIntoView({ block: "end", behavior: "smooth" });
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

/** Beside the title of the section: the ready-made sets, and what else can be done with a set. */
export function BlockSets({ blocks, hasProject }: { blocks: BlocksState; hasProject: boolean }) {
  const { view } = blocks;
  return view && <SetsOf blocks={blocks} view={view} hasProject={hasProject} disabled={Boolean(view.locked)} />;
}

function SetsOf({ blocks, view, hasProject, disabled }: {
  blocks: BlocksState; view: BlocksView; hasProject: boolean; disabled: boolean;
}) {
  const tr = useT();
  const own = savedName(view, view.on);
  const preset = presetOf(view, view.on);
  const here = view.source === "project";
  const keep = async () => {
    const name = await promptDialog({ title: tr("web.blocks.keep_title"), message: tr("web.blocks.keep_hint"), initial: own });
    if (name?.trim()) await blocks.keep(name.trim(), view.on);
  };
  const saved = view.saved ?? [];
  const items: MenuEntry[] = [
    ...saved.map((set) => ({
      label: set.name, checked: sameSet(set.blocks, view.on), disabled,
      onSelect: () => { void blocks.choose(set.blocks); },
    })),
    ...(saved.length ? ["separator" as const] : []),
    { label: tr("web.blocks.keep"), icon: <Icon name="plus" size={14} />, onSelect: () => { void keep(); } },
    ...(own ? [{ label: tr("web.blocks.forget", { name: own }), icon: <Icon name="trash" size={14} />, danger: true,
      onSelect: () => { void blocks.keep(own, null); } }] : []),
    ...(hasProject ? ["separator" as const, {
      label: tr("web.blocks.project_only"), on: here, disabled,
      onSelect: () => { void (here ? blocks.leaveProject() : blocks.choose(view.on, "project")); },
    }] : []),
  ];
  return <div className="blocks-bar">
    {here && <span className="tag">{tr("web.blocks.project_only")}</span>}
    <SegmentedControl ariaLabel={tr("web.blocks.sets")} value={own && !preset ? own : preset} disabled={disabled}
      onChange={(name) => { void blocks.usePreset(name); }}
      options={[
        ...PRESETS.map((name) => ({ value: name as string, label: tr(`web.blocks.preset.${name}`),
          title: tr("web.blocks.tokens", { count: fixedTokens(view, presetBlocks(view, name)).toLocaleString() }) })),
        ...(own && !preset ? [{ value: own, label: own }] : []),
      ]} />
    <MenuButton label={tr("web.blocks.more")} items={items}><Icon name="dots" size={16} /></MenuButton>
  </div>;
}

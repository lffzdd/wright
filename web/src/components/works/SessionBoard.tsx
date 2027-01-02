import { CaretDown } from "@phosphor-icons/react";
import { useState, type FormEvent, type ReactNode } from "react";
import { mixOf, type Mix } from "../../app/useMixes";
import { fixedTokens, withSearch } from "../../blocks";
import { useT } from "../../i18n";
import type { BlocksView, BlockView, Work } from "../../types";
import { BlockIcon } from "../panels/settings/blocks/BlockIcon";
import { setupOf } from "../panels/settings/blocks/setup";
import type { Place } from "../panels/settings/entries";
import { MenuButton, type MenuEntry } from "../ui/Menu";
import { useMixWords } from "./mixWords";
import { boardOf, brickOf, fromBoard, isWork, workOfBrick } from "./workBricks";
import { WorkIcon } from "./WorkIcon";

export type BoardActions = {
  works: Work[];
  recent: Mix[];
  onPick: (id: string) => void;
  /** These blocks, for this conversation only; null for those of the preset. */
  onMix: (mix: Mix | null) => void;
  /** Keeps what is on the board as a preset of its own. Missing where none can be made. */
  onSave?: (name: string, like: Work, blocks: string[]) => Promise<string | null>;
  onManage: () => void;
  openSection?: (section: Place) => void;
};

/** What one conversation is done with: a preset, and any block of it put on or taken off with one click. */
export function SessionBoard({ work, view, base, blocks, note, compact = false, ...actions }: BoardActions & {
  work: Work;
  /** Null until it is known; a phone never learns it, and picks a preset only. */
  view: BlocksView | null;
  /** The blocks of the preset, and those that are on. */
  base: string[];
  blocks: string[];
  note?: ReactNode;
  /** With little room the presets are in a menu, and what the blocks weigh is told elsewhere. */
  compact?: boolean;
}) {
  const tr = useT();
  const { works, recent, onPick, onMix, onManage } = actions;
  const words = useMixWords(works);
  const helpers = works.filter(({ id }) => [...base, ...blocks].includes(brickOf(id)));
  const known = recent.filter((mix) => works.some(({ id }) => id === mix.work));
  const unusable = view?.blocks.filter(({ needs }) => needs).map(({ id }) => id) ?? [];
  const mix = mixOf(work.id, base, blocks, unusable);
  const put = (given: string[]) => {
    const next = fromBoard(blocks, given);
    onMix(mixOf(work.id, base, [...next.blocks, ...next.works.map(brickOf)], unusable));
  };
  const toggle = (id: string) => put(blocks.includes(id) ? blocks.filter((other) => other !== id) : [...blocks, id]);
  return <div className="session-board">
    {!compact && <div className="board-presets" role="group" aria-label={tr("web.work.choose")}>
      {works.map((item) => <button type="button" key={item.id} className="board-preset" aria-pressed={item.id === work.id}
        data-tip={item.description || undefined} onClick={() => onPick(item.id)}>
        <WorkIcon work={item} /><span>{item.name}</span></button>)}
      {known.length > 0 && <span className="board-recent">{tr("web.board.recent")}</span>}
      {known.map((item) => <button type="button" key={`${item.work} ${item.blocks.join()}`} className="board-preset"
        data-tip={words(item).all} onClick={() => onMix(item)}>
        <WorkIcon work={works.find(({ id }) => id === item.work)} /><span>{words(item).short}</span></button>)}
    </div>}
    {view && <Pegs view={view} blocks={blocks} work={work} openSection={actions.openSection}
      onToggle={toggle} />}
    {view && helpers.length > 0 && <div className="board-helpers" role="group" aria-label={tr("web.board.helpers")}>
      <span>{tr("web.board.helpers")}</span>
      {helpers.map((item) => <button type="button" key={item.id} className="board-preset"
        aria-pressed={blocks.includes(brickOf(item.id))} data-tip={item.description || undefined}
        onClick={() => toggle(brickOf(item.id))}><WorkIcon work={item} /><span>{item.name}</span></button>)}
    </div>}
    <div className="board-foot">
      {view && !compact && <Weight view={view} work={work} works={works} blocks={blocks} />}
      {mix && <button type="button" className="text-button" onClick={() => onMix(null)}>{tr("web.board.undo")}</button>}
      {view && blocks.some((id) => !unusable.includes(id))
        && <button type="button" className="text-button" onClick={() => put([])}>{tr("web.board.clear")}</button>}
      {mix && actions.onSave && <KeepAsPreset onSave={(name) => actions.onSave?.(name, work, blocks)} />}
      {note && <span className="hint">{note}</span>}
      {compact ? <PresetMenu {...{ work, works, onPick, onMix, onManage, words }} recent={known} />
        : <button type="button" className="text-button board-manage" onClick={onManage}>{tr("web.work.manage")}</button>}
    </div>
  </div>;
}

function PresetMenu({ work, works, recent, words, onPick, onMix, onManage }: Pick<
  BoardActions, "works" | "recent" | "onPick" | "onMix" | "onManage"
> & { work: Work; words: ReturnType<typeof useMixWords> }) {
  const tr = useT();
  const items: MenuEntry[] = works.map((item) => ({
    label: item.name, icon: <WorkIcon work={item} />, checked: item.id === work.id, onSelect: () => onPick(item.id),
  }));
  if (recent.length) {
    items.push({ section: tr("web.board.recent") }, ...recent.map((mix) => ({
      label: words(mix).short, icon: <WorkIcon work={works.find(({ id }) => id === mix.work)} />,
      onSelect: () => onMix(mix),
    })));
  }
  items.push("separator", { label: tr("web.work.manage"), onSelect: onManage });
  return <MenuButton label={tr("web.board.switch")} className="text-button board-manage" items={items}>
    {tr("web.board.switch")} <CaretDown size={9} weight="bold" />
  </MenuButton>;
}

function Weight({ view, work, works, blocks }: { view: BlocksView; work: Work; works: Work[]; blocks: string[] }) {
  const tr = useT();
  // Subagents of other presets come with that block.
  const helpers = blocks.includes("agents") ? works.filter(({ id }) => blocks.includes(brickOf(id))) : [];
  const total = fixedTokens(boardOf(view, {
    ...work, blocks: ready(view, blocks.filter((id) => !isWork(id))), works: blocks.filter(isWork).map(workOfBrick),
  }, helpers));
  return <span className="board-weight" data-tip={tr("web.board.weight_tip")}>
    {tr("web.board.weight", { count: total.toLocaleString() })}</span>;
}

const ready = (view: BlocksView, blocks: string[]) => blocks.filter(
  (id) => !view.blocks.some((block) => block.id === id && block.needs));

/** Every block in a place of its own, where it stays: in it, or an empty hole. */
function Pegs({ view, blocks, work, onToggle, openSection }: {
  view: BlocksView; blocks: string[]; work: Work;
  onToggle: (id: string) => void; openSection?: (section: Place) => void;
}) {
  const tr = useT();
  const shown = boardOf({ ...view, blocks: withSearch(view, blocks) }, work, []).blocks.filter(({ id }) => !isWork(id));
  return <div className="board-pegs" role="group" aria-label={tr("web.board.blocks")}>
    {shown.map((block) => <Peg key={block.id} block={block} on={blocks.includes(block.id) && !block.needs}
      onClick={() => {
        const place = setupOf(block);
        if (!block.needs) onToggle(block.id);
        else if (place) openSection?.(place);
      }} />)}
  </div>;
}

function Peg({ block, on, onClick }: { block: BlockView; on: boolean; onClick: () => void }) {
  const tr = useT();
  const { id, group, needs, tokens } = block;
  let about = tr("web.board.weight", { count: tokens.toLocaleString() });
  if (needs) about = tr(`web.blocks.needs.${needs}`);
  else if (!tokens && block.tools.length) about = tr("web.blocks.on_demand");
  return <button type="button" className="peg" data-group={group} data-peg={id} aria-pressed={on}
    data-missing={needs || undefined} aria-disabled={needs === "system" || undefined}
    data-tip={`${tr(`web.block.${id}.hint`)} · ${about}`} onClick={onClick}>
    <BlockIcon id={id} size={15} /><span>{tr(`web.block.${id}`)}</span>
  </button>;
}

/** A name in place, and it is one of the presets. */
function KeepAsPreset({ onSave }: { onSave: (name: string) => unknown }) {
  const tr = useT();
  const [name, setName] = useState<string | null>(null);
  if (name === null) {
    return <button type="button" className="text-button" onClick={() => setName("")}>{tr("web.board.save")}</button>;
  }
  const save = (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim()) return;
    void Promise.resolve(onSave(name.trim())).then(() => setName(null));
  };
  return <form className="board-name" onSubmit={save}>
    <input className="input" autoFocus maxLength={60} value={name} placeholder={tr("web.board.name")}
      aria-label={tr("web.board.name")}
      onChange={(event) => setName(event.target.value)}
      onKeyDown={(event) => { if (event.key === "Escape") { event.stopPropagation(); setName(null); } }} />
    <button type="submit" className="button primary" disabled={!name.trim()}>{tr("web.work.save")}</button>
  </form>;
}

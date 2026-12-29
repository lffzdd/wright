import { useEffect, useRef, useState } from "react";
import { GearSix } from "@phosphor-icons/react";
import { api } from "../../api";
import {
  fixedTokens, presetBlocks, presetOf, PRESETS, sameSet, savedName, shortTokens, together,
} from "../../blocks";
import { useT } from "../../i18n";
import type { BlocksView } from "../../types";
import { BlockIcon } from "../panels/settings/blocks/BlockIcon";
import type { MenuEntry } from "../ui/Menu";
import { Select } from "../ui/Select";

type Shared = { onManage: () => void; onError: (error: unknown) => void };

/** The blocks of a conversation that runs. `moment` changes when they may have, such as after a turn. */
export function SessionBlocksPill({ sessionId, moment, ...shared }: Shared & { sessionId: string; moment: unknown }) {
  const [view, setView] = useState<BlocksView | null>(null);
  const latest = useRef(0);
  useEffect(() => {
    const request = ++latest.current;
    // An older server, or a session that is just closing, has none to show.
    api.sessionBlocks(sessionId).then((next) => { if (request === latest.current) setView(next); }, () => undefined);
    return () => { latest.current += 1; };
  }, [sessionId, moment]);
  const choose = (blocks: string[] | null) => {
    const request = ++latest.current;
    const before = view;
    if (blocks) setView((now) => now && { ...now, on: blocks, preset: presetOf(now, blocks), own: true });
    api.setSessionBlocks(sessionId, blocks).then(
      (next) => { if (request === latest.current) setView(next); },
      (error) => { if (request === latest.current) setView(before); shared.onError(error); },
    );
  };
  return view?.blocks ? <BlocksPill view={view} own={Boolean(view.own)} choose={choose} {...shared} /> : null;
}

/** The blocks of a conversation that does not exist yet: those of the settings until some are chosen. */
export function DraftBlocksPill({ projectId, chosen, own, onChoose, settings, ...shared }: Shared & {
  projectId: string | null; chosen?: string[]; onChoose: (blocks?: string[]) => void; settings: unknown;
  /** Those of the work it starts as. */
  own?: string[];
}) {
  const [view, setView] = useState<BlocksView | null>(null);
  useEffect(() => {
    // The settings are read after the sign-in, so nothing is asked for before there are any.
    if (!settings) return undefined;
    let current = true;
    api.blocks(projectId).then((next) => { if (current) setView(next); }, () => undefined);
    return () => { current = false; };
  }, [projectId, settings]);
  if (!view?.blocks) return null;
  const on = chosen ?? own?.filter((id) => view.blocks.some((block) => block.id === id && !block.needs));
  const shown = on ? { ...view, on, preset: presetOf(view, on) } : view;
  return <BlocksPill view={shown} own={Boolean(chosen)} fresh
    choose={(blocks) => onChoose(blocks ?? undefined)} {...shared} />;
}

function BlocksPill({ view, own, fresh = false, choose, onManage }: Shared & {
  /** Nothing has been sent yet, so a change costs nothing extra. */
  fresh?: boolean; view: BlocksView; own: boolean; choose: (blocks: string[] | null) => void;
}) {
  const tr = useT();
  const { on } = view;
  const saved = savedName(view, on);
  let name = tr("web.blocks.preset.own");
  if (view.preset) name = tr(`web.blocks.preset.${view.preset}`);
  else if (saved) name = saved;
  const count = (blocks: string[]) => shortTokens(fixedTokens(view, blocks));
  const set = (label: string, blocks: string[], checked: boolean): MenuEntry => ({
    label, checked, end: <span className="blocks-cost">{count(blocks)}</span>, onSelect: () => choose(blocks),
  });
  const toggle = (id: string) => (
    choose(together(on, on.includes(id) ? on.filter((item) => item !== id) : [...on, id])));
  const items: MenuEntry[] = [
    ...PRESETS.map((id) => set(tr(`web.blocks.preset.${id}`), presetBlocks(view, id), view.preset === id)),
    ...(view.saved ?? []).map((item) => set(item.name, item.blocks, !view.preset && sameSet(item.blocks, on))),
    ...(own ? [{ label: tr("web.blocks.follow"), onSelect: () => choose(null) }] : []),
    "separator",
    ...view.blocks.filter(({ needs }) => !needs).map((block) => ({
      label: tr(`web.block.${block.id}`), icon: <BlockIcon id={block.id} size={14} />, on: on.includes(block.id),
      end: <span className="blocks-cost">{shortTokens(block.tokens)}</span>,
      onSelect: () => toggle(block.id),
    })),
  ];
  return <Select className="select composer-pill pill select-blocks" ariaLabel={tr("web.blocks.pill")} value={name}
    valueLabel={name} valueSuffix={shortTokens(fixedTokens(view))} leading={<BlockIcon id="pill" size={13} />}
    title={`${tr("web.blocks.total", { count: fixedTokens(view).toLocaleString() })} · ${tr("web.blocks.every_request")}`}
    placement="above" wide menuHeader={tr("web.blocks.this_session")} menuItems={items} onChange={() => undefined}
    menuHeaderAction={{ label: tr("web.blocks.manage"), icon: <GearSix size={14} />, onSelect: onManage }}
    menuFooter={fresh ? undefined : <p className="blocks-note">{tr("web.blocks.next_message")}</p>} />;
}

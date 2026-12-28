import { CaretDown } from "@phosphor-icons/react";
import { useT } from "../../../i18n";
import { confirmDialog, promptDialog } from "../../ui/dialogs";
import { Icon } from "../../ui/Icon";
import { MenuButton, type MenuAction, type MenuEntry } from "../../ui/Menu";
import { relativeTime } from "../memory/labels";
import { KNOWN_MARKETS, marketTitle } from "./knownMarkets";
import type { Marketplaces } from "./useMarketplaces";

/** Which lists of plugins are used: the well-known ones as switches, and any other that was added. */
export function MarketPicker({ lists }: { lists: Marketplaces }) {
  const tr = useT();
  const { busy } = lists;
  const markets = lists.markets ?? [];
  const others = markets.filter((market) => !KNOWN_MARKETS.some((known) => known.name === market.name));
  const add = async () => {
    const source = await promptDialog({
      title: tr("web.plugins.market.add"), message: tr("web.plugins.market.add_hint"),
      placeholder: tr("web.plugins.source_placeholder"), confirmLabel: tr("web.plugins.market.add_action"),
    });
    if (source?.trim()) await lists.add(source.trim());
  };
  const remove = async (name: string) => {
    const title = tr("web.plugins.remove_confirm", { name });
    if (await confirmDialog({ title, message: tr("web.plugins.market.remove_hint"), danger: true })) await lists.remove(name);
  };
  const known = KNOWN_MARKETS.map(({ name, source }): MenuAction => {
    const market = markets.find((item) => item.name === name);
    const count = market?.updated ? <span className="menu-time">{market.plugins.length}</span> : undefined;
    return {
      label: marketTitle(name, tr), hint: tr(`web.plugins.known.${name}.hint`), end: count,
      on: Boolean(market) || busy === source, disabled: Boolean(busy),
      onSelect: () => { void (market ? lists.remove(name) : lists.add(source)); },
    };
  });
  const own = others.map((market): MenuAction => ({
    label: market.name, hint: market.source, end: <span className="menu-time">{market.plugins.length}</span>,
    on: true, disabled: Boolean(busy), onSelect: () => { void remove(market.name); },
  }));
  const updated = markets.map((market) => market.updated ?? 0).filter(Boolean);
  const pinned: MenuEntry[] = [
    { label: tr("web.plugins.market.add_other"), icon: <Icon name="plus" size={14} />, disabled: Boolean(busy), onSelect: () => { void add(); } },
    {
      label: tr(busy ? "web.plugins.market.refreshing" : "web.plugins.market.refresh"), icon: <Icon name="retry" size={14} />,
      hint: updated.length
        ? tr("web.plugins.market.updated", { time: relativeTime(tr, new Date(Math.min(...updated) * 1000).toISOString()) }) : undefined,
      disabled: Boolean(busy) || !markets.length, onSelect: () => { void lists.refresh(); },
    },
  ];
  return <MenuButton className="button plugin-market-pick" label={tr("web.plugins.market.which")} wide items={[...known, ...own]} pinned={pinned}>
    {markets.length === 1 ? marketTitle(markets[0].name, tr) : tr("web.plugins.market.some", { count: markets.length })}
    <CaretDown size={11} weight="bold" />
  </MenuButton>;
}

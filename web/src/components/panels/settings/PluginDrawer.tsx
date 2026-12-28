import { useT } from "../../../i18n";
import type { PluginRow } from "../../../types";
import { Drawer } from "../../ui/Drawer";
import { Icon } from "../../ui/Icon";
import { aboutInstalled, versionAndSource } from "./knownMarkets";
import { ListingHead, PartIcon } from "./ListingCard";
import { useListingFacts } from "./MarketCard";
import { limitsOf, partsOf, programSummary, programText } from "./pluginText";
import type { PluginInstall, PluginWindow } from "./usePluginInstall";

/** One plugin up close: what it brings, what it runs, and what will not work here. */
export function PluginDrawer({ shown, install }: { shown: PluginWindow; install: PluginInstall }) {
  const tr = useT();
  const facts = useListingFacts();
  const { listing, market, plugin, programs, update, installed } = shown;
  const { busy, error, close } = install;
  const title = listing?.title ?? plugin?.name ?? "";
  const limits = plugin ? limitsOf(plugin, tr) : [];
  const trust = programs.length > 0;
  // An update asks only about the programs that are new.
  const runs = trust ? programs : plugin?.programs ?? [];
  const offered = !installed && !listing?.installed;
  const action = () => {
    if (busy && plugin) return tr("web.plugins.installing");
    if (trust) return tr(`web.plugins.trust_${update ? "update" : "install"}`);
    return tr(update ? "web.plugins.update" : "web.plugins.install");
  };
  const footer = <>
    <div className="drawer-links">
      {listing?.homepage && <a className="text-button" href={listing.homepage} target="_blank" rel="noreferrer">
        <Icon name="external" size={12} />{tr("web.plugins.homepage")}</a>}
      {listing?.code && <a className="text-button" href={listing.code} target="_blank" rel="noreferrer">
        <Icon name="external" size={12} />{tr("web.plugins.code")}</a>}
    </div>
    {offered && <button type="button" className="button primary" disabled={!plugin || Boolean(busy)}
      onClick={() => { void install.confirm(shown); }}>{action()}</button>}
  </>;
  const by = listing ? facts(listing, market) : plugin && versionAndSource(plugin, tr);
  return <Drawer title={title} head={<ListingHead name={title} by={by ?? ""} />} onClose={close} className="plugin-drawer"
    footer={(listing?.homepage || listing?.code || offered) && footer}>
    <p>{listing?.description || (plugin && aboutInstalled(plugin, tr))}</p>
    {error && <p className="settings-problem" role="alert">{error}</p>}
    {!plugin && !error && <p className="hint" role="status">{tr("web.plugins.looking")}</p>}
    {runs.length > 0 && <Programs lines={runs} />}
    {plugin && <PluginContents plugin={plugin} />}
    {limits.length > 0 && <div className="plugin-limits">
      <b><Icon name="info" size={14} />{tr("web.plugins.limits")}</b>
      <ul>{limits.map((line) => <li key={line}>{line}</li>)}</ul>
    </div>}
  </Drawer>;
}

/** Everything it brings, by kind; the first kind is open. */
function PluginContents({ plugin }: { plugin: PluginRow }) {
  const tr = useT();
  const groups = partsOf(plugin, tr);
  if (!groups.length) return null;
  return <section className="plugin-contents">
    <h3>{tr("web.plugins.contents")}</h3>
    <div>{groups.map(({ kind, parts }, index) => <details key={kind} open={index === 0}>
      <summary><PartIcon kind={kind} size={16} /><b>{tr(`web.plugins.kind.${kind}`)}</b>
        <span className="hint">{parts.length}</span><Icon name="chevron" size={13} /></summary>
      <ul>{parts.map((part) => <li key={part.title ?? part.name} title={part.title}>
        <b>{part.name}</b>{part.about && <span title={part.about}>{part.about}</span>}</li>)}</ul>
    </details>)}</div>
  </section>;
}

/** What it starts by itself, in a few words, with the commands as they are one click away. */
function Programs({ lines }: { lines: string[] }) {
  const tr = useT();
  const short = [...new Set(lines.map((line) => programSummary(line, tr)))];
  return <div className="plugin-programs">
    <Icon name="alert" size={15} />
    <div>
      {short.map((line) => <b key={line}>{line}</b>)}
      <span>{tr("web.plugins.trust_hint")}</span>
      <details><summary>{tr("web.plugins.whole_command")}</summary>
        <ul>{lines.map((line) => <li key={line}><code>{programText(line, tr)}</code></li>)}</ul></details>
    </div>
  </div>;
}

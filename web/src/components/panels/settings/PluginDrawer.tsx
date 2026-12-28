import { useT } from "../../../i18n";
import { Drawer } from "../../ui/Drawer";
import { Icon } from "../../ui/Icon";
import { limitsOf, partsOf, programText } from "./pluginText";
import { LetterTile, useListingFacts } from "./PluginTile";
import type { PluginInstall, PluginWindow } from "./usePluginInstall";

/** One plugin up close: what it brings, what it runs, and what will not work here. */
export function PluginDrawer({ shown, install }: { shown: PluginWindow; install: PluginInstall }) {
  const tr = useT();
  const facts = useListingFacts();
  const { listing, plugin, programs, update, installed } = shown;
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
    {listing?.code && <a className="button" href={listing.code} target="_blank" rel="noreferrer">
      <Icon name="external" size={13} />{tr("web.plugins.code")}</a>}
    {offered && <button type="button" className="button primary" disabled={!plugin || Boolean(busy)}
      onClick={() => { void install.confirm(shown); }}>{action()}</button>}
  </>;
  return <Drawer title={title} onClose={close} className="plugin-drawer" footer={(listing?.code || offered) && footer}>
    <div className="plugin-drawer-head">
      <LetterTile name={title} />
      <span className="hint">{listing ? facts(listing) : [plugin?.version, plugin?.source].filter(Boolean).join(" · ")}</span>
    </div>
    <p>{listing?.description || plugin?.description}</p>
    {listing?.homepage && <a className="text-button" href={listing.homepage} target="_blank" rel="noreferrer">
      <Icon name="external" size={12} />{tr("web.plugins.homepage")}</a>}
    {error && <p className="settings-problem" role="alert">{error}</p>}
    {!plugin && !error && <p className="hint" role="status">{tr("web.plugins.looking")}</p>}
    {runs.length > 0 && <div className="plugin-limits">
      <b><Icon name="alert" size={13} />{tr("web.plugins.trust_hint")}</b>
      <ul>{runs.map((line) => <li key={line}><code>{programText(line, tr)}</code></li>)}</ul>
    </div>}
    {limits.length > 0 && <div className="plugin-limits">
      <b><Icon name="alert" size={13} />{tr("web.plugins.limits")}</b>
      <ul>{limits.map((line) => <li key={line}>{line}</li>)}</ul>
    </div>}
    {plugin && partsOf(plugin).map(([key, values]) => <section key={key} className="plugin-parts">
      <h3>{tr(`web.plugins.${key}`)}<span className="fold-count">{values.length}</span></h3>
      <ul>{values.map((value) => <li key={value}><code>{value}</code></li>)}</ul>
    </section>)}
  </Drawer>;
}

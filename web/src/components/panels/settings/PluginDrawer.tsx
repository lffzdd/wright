import { useT } from "../../../i18n";
import type { PluginParts, PluginRow } from "../../../types";
import { Drawer } from "../../ui/Drawer";
import { Icon } from "../../ui/Icon";
import { aboutInstalled, versionAndSource } from "./knownMarkets";
import { ListingHead, PartIcon, SourceLinks } from "./ListingCard";
import { useListingFacts } from "./MarketCard";
import { limitsOf, PART_KINDS, partsOf, programSummary, programText } from "./pluginText";
import type { PluginInstall, PluginWindow } from "./usePluginInstall";

/** One plugin up close: what it brings, what it runs, and what will not work here. */
export function PluginDrawer({ shown, install }: { shown: PluginWindow; install: PluginInstall }) {
  const tr = useT();
  const facts = useListingFacts();
  const { listing, market, parts, plugin, programs, update, installed } = shown;
  const { busy, error, close } = install;
  const problem = error || shown.failed;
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
  const footer = offered && <button type="button" className="button primary" disabled={!plugin || Boolean(busy)}
    onClick={() => { void install.confirm(shown); }}>{action()}</button>;
  const by = listing ? facts(listing, market) : plugin && versionAndSource(plugin, tr);
  return <Drawer title={title} head={<ListingHead name={title} by={by ?? ""} />} onClose={close} className="plugin-drawer" footer={footer}>
    <p>{listing?.description || (plugin && aboutInstalled(plugin, tr))}</p>
    <SourceLinks code={listing?.code} website={listing?.homepage} />
    {problem && <p className="settings-problem" role="alert">{problem}</p>}
    {!plugin && !problem && <PluginOutline parts={parts} />}
    {runs.length > 0 && <Programs lines={runs} />}
    {plugin && <PluginContents plugin={plugin} />}
    {limits.length > 0 && <div className="plugin-limits">
      <b><Icon name="info" size={14} />{tr("web.plugins.limits")}</b>
      <ul>{limits.map((line) => <li key={line}>{line}</li>)}</ul>
    </div>}
  </Drawer>;
}

const Unknown = () => <div className="plugin-outline"><span className="listing-tag waiting" aria-hidden="true" /></div>;

/** Stands in for the contents while they are read: the kinds are known from the list. */
function PluginOutline({ parts }: { parts?: PluginParts | null }) {
  const tr = useT();
  const kinds = PART_KINDS.filter((kind) => parts?.[kind]);
  return <section className="plugin-contents" aria-busy="true">
    <h3>{tr("web.plugins.contents")}</h3>
    <div>{!kinds.length && <><Unknown /><Unknown /></>}{kinds.map((kind) => <div key={kind} className="plugin-outline">
      <PartIcon kind={kind} size={16} /><b>{tr(`web.plugins.kind.${kind}`)}</b><span className="hint">{parts?.[kind]}</span>
    </div>)}</div>
    <p className="hint" role="status">{tr("web.plugins.looking")}</p>
  </section>;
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

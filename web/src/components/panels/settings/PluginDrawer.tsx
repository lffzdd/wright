import { useT } from "../../../i18n";
import type { PluginParts, PluginRow } from "../../../types";
import { Icon } from "../../ui/Icon";
import { aboutInstalled, versionAndSource } from "./knownMarkets";
import { PartIcon } from "./ListingCard";
import { ListingDrawer, Programs } from "./ListingDrawer";
import { useListingFacts } from "./MarketCard";
import { limitsOf, PART_KINDS, partsOf, programSummary, programText } from "./pluginText";
import type { PluginInstall, PluginWindow } from "./usePluginInstall";

/** One plugin up close: what it brings, what it runs, and what will not work here. */
export function PluginDrawer({ shown, install }: { shown: PluginWindow; install: PluginInstall }) {
  const tr = useT();
  const facts = useListingFacts();
  const { listing, market, parts, plugin, programs, update } = shown;
  const { busy, error, close } = install;
  const problem = error || shown.failed;
  const title = listing?.title ?? plugin?.name ?? "";
  const trust = programs.length > 0;
  // An update asks only about the programs that are new.
  const runs = trust ? programs : plugin?.programs ?? [];
  const offered = !listing?.installed;
  const action = () => {
    if (busy && plugin) return tr("web.plugins.installing");
    if (trust) return tr(`web.plugins.trust_${update ? "update" : "install"}`);
    return tr(update ? "web.plugins.update" : "web.plugins.install");
  };
  const footer = offered && <button type="button" className="button primary" disabled={!plugin || Boolean(busy)}
    onClick={() => { void install.confirm(shown); }}>{action()}</button>;
  const by = listing ? facts(listing, market) : plugin && versionAndSource(plugin, tr);
  return <ListingDrawer name={title} by={by ?? ""} about={listing?.description || (plugin && aboutInstalled(plugin, tr))}
    code={listing?.code} website={listing?.homepage} problem={problem} onClose={close} footer={footer}>
    {!plugin && !problem && <PluginOutline parts={parts} />}
    {plugin && <PluginDetails plugin={plugin} runs={runs} />}
  </ListingDrawer>;
}

/** What it starts by itself, everything it brings, and what will not work here. */
export function PluginDetails({ plugin, runs }: { plugin: PluginRow; runs: string[] }) {
  const tr = useT();
  const limits = limitsOf(plugin, tr);
  return <>
    {runs.length > 0 && <Programs hint={tr("web.plugins.trust_hint")}
      programs={runs.map((line) => ({ short: programSummary(line, tr), whole: programText(line, tr) }))} />}
    <PluginContents plugin={plugin} />
    {limits.length > 0 && <div className="plugin-limits">
      <b><Icon name="info" size={14} />{tr("web.plugins.limits")}</b>
      <ul>{limits.map((line) => <li key={line}>{line}</li>)}</ul>
    </div>}
  </>;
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

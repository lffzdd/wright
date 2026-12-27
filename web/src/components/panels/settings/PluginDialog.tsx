import { useRef } from "react";
import { useT } from "../../../i18n";
import { formatTokens } from "../../../numbers";
import { Icon } from "../../ui/Icon";
import { isImeComposing, trapTabKey, useRestoreFocus } from "../../ui/keyboard";
import { categoryLabel, limitsOf, partsOf, programText } from "./pluginText";
import type { PluginInstall, PluginWindow } from "./usePluginInstall";

/** One plugin before it is installed or updated: what it brings, what it runs, and what will not work here. */
export function PluginDialog({ shown, install }: { shown: PluginWindow; install: PluginInstall }) {
  const tr = useT();
  const box = useRef<HTMLElement>(null);
  useRestoreFocus();
  const { listing, plugin, programs, update } = shown;
  const { busy, error, close } = install;
  const limits = plugin ? limitsOf(plugin, tr) : [];
  const trust = programs.length > 0;
  const facts = listing && [
    listing.author, categoryLabel(listing.category, tr),
    listing.installs > 0 && tr("web.plugins.installs", { count: formatTokens(listing.installs) }),
  ].filter(Boolean).join(" · ");
  const action = () => {
    if (busy && plugin) return tr("web.plugins.installing");
    if (trust) return tr(`web.plugins.trust_${update ? "update" : "install"}`);
    return tr(update ? "web.plugins.update" : "web.plugins.install");
  };
  return <div className="small-dialog-backdrop" onPointerDown={(event) => { if (event.target === event.currentTarget) close(); }}>
    <section ref={box} className="small-dialog plugin-dialog" role="dialog" aria-modal="true" aria-labelledby="plugin-dialog-title"
      onKeyDown={(event) => {
        if (isImeComposing(event)) return;
        trapTabKey(box.current, event);
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
      }}>
      <header>
        <h2 id="plugin-dialog-title">{listing?.title ?? plugin?.name}</h2>
        {facts && <span className="hint">{facts}</span>}
        {listing?.homepage && <a className="text-button" href={listing.homepage} target="_blank" rel="noreferrer">
          <Icon name="external" size={12} />{tr("web.plugins.homepage")}</a>}
      </header>
      <div className="plugin-dialog-body">
        <p>{listing?.description || plugin?.description}</p>
        {!plugin && !error && <p className="hint" role="status">{tr("web.plugins.looking")}</p>}
        {limits.length > 0 && <div className="plugin-limits">
          <b><Icon name="alert" size={13} />{tr("web.plugins.limits")}</b>
          <ul>{limits.map((line) => <li key={line}>{line}</li>)}</ul>
        </div>}
        {trust && <PartList title={tr("web.plugins.trust_hint")} values={programs.map((line) => programText(line, tr))} />}
        {plugin && partsOf(plugin).map(([key, values]) => <PartList key={key} title={tr(`web.plugins.${key}`)} values={values} />)}
      </div>
      {error && <p className="settings-problem" role="alert">{error}</p>}
      <div className="small-dialog-actions">
        <button type="button" className="button" autoFocus onClick={close}>{tr("web.cancel")}</button>
        {!listing?.installed && <button type="button" className="button primary" disabled={!plugin || Boolean(busy)}
          onClick={() => { void install.confirm(shown); }}>{action()}</button>}
      </div>
    </section>
  </div>;
}

function PartList({ title, values }: { title: string; values: readonly string[] }) {
  return <div className="plugin-parts">
    <b>{title}</b>
    <ul>{values.map((value) => <li key={value}><code>{value}</code></li>)}</ul>
  </div>;
}

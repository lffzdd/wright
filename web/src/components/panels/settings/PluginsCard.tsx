import { useState, type FormEvent } from "react";
import { useT } from "../../../i18n";
import type { PluginRow } from "../../../types";
import { Icon } from "../../ui/Icon";
import { isImeComposing } from "../../ui/keyboard";
import { MenuButton, type MenuEntry } from "../../ui/Menu";
import { Select } from "../../ui/Select";
import { Segmented, Switch } from "../capability";
import { Field } from "../shared";
import { aboutInstalled, versionAndSource } from "./knownMarkets";
import { PluginMarket, type McpHost } from "./PluginMarket";
import { ListingCard, PartTags } from "./ListingCard";
import { limitsOf, partsOfRow } from "./pluginText";
import type { PluginsState } from "./resources";
import type { PluginInstall } from "./usePluginInstall";
import { Tag } from "../../ui/Tag";

type View = "installed" | "market";

/** The installed plugins, and where more are found. */
export function PluginsCard({ plugins, install, servers, adding, onAdded, onOpen, onToggle, onRemove }: {
  plugins: PluginsState; install: PluginInstall; servers: McpHost;
  /** The form for an address is open. */
  adding: boolean; onAdded: () => void;
  onOpen: (name: string) => void; onRemove: (plugin: PluginRow) => void;
  onToggle: (plugin: PluginRow, enabled: boolean) => void;
}) {
  const tr = useT();
  const [chosen, setChosen] = useState<View | null>(null);
  const rows = plugins.data?.plugins;
  if (!rows) return plugins.error ? <p className="settings-problem settings-gated" role="alert">{plugins.error}</p> : null;

  // Someone without plugins came to find one.
  const view = chosen ?? (rows.length ? "installed" : "market");
  return <div className="mcp-card">
    <Segmented<View> label={tr("web.tools.tab.plugins")} value={view} onChange={setChosen} options={[
      { value: "installed", label: `${tr("web.plugins.tab_installed")} ${rows.length}` },
      { value: "market", label: tr("web.plugins.tab_market") },
    ]} />
    {adding && <AddForm install={install} close={() => { install.say(""); onAdded(); }} done={onAdded} />}
    <div className="mcp-copy-status" role="status">{install.notice}</div>
    {install.error && !install.shown && <p className="settings-problem" role="alert">{install.error}</p>}
    {view === "market" && <PluginMarket install={install} plugins={rows} servers={servers} />}
    {view === "installed" && rows.length > 0 && <ul className="listing-grid">
      {rows.map((plugin) => <PluginItem key={plugin.name} plugin={plugin} busy={install.busy === plugin.name}
        onOpen={() => onOpen(plugin.name)} onToggle={(enabled) => onToggle(plugin, enabled)}
        onUpdate={() => { void install.update(plugin); }} onRemove={() => onRemove(plugin)} />)}
    </ul>}
    {view === "installed" && !rows.length && <p className="rule-empty">{tr("web.plugins.none")}</p>}
  </div>;
}

/** Installs from an address or a folder that is in no list. */
function AddForm({ install, close, done }: { install: PluginInstall; close: () => void; done: () => void }) {
  const tr = useT();
  const [source, setSource] = useState("");
  const [name, setName] = useState("");
  const [names, setNames] = useState<string[]>([]);
  const busy = Boolean(install.busy);
  const changeSource = (value: string) => { setSource(value); setNames([]); setName(""); };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void install.install({ source: source.trim(), name }, undefined, (listed) => { setNames(listed); setName(""); })
      .then((installed) => { if (installed) done(); });
  };
  return <form className="mcp-form" onSubmit={submit} onKeyDown={(event) => {
    if (isImeComposing(event)) return;
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
  }}>
    <Field label={tr("web.plugins.source")}>
      <input className="mono-input" value={source} spellCheck={false} autoFocus disabled={busy}
        placeholder={tr("web.plugins.source_placeholder")} onChange={(event) => changeSource(event.target.value)}
        onKeyDown={(event) => { if (isImeComposing(event) && event.key === "Enter") event.preventDefault(); }} />
    </Field>
    {names.length > 0 && <div className="dialog-field"><span>{tr("web.plugins.which")}</span>
      <Select className="field-select" ariaLabel={tr("web.plugins.which")} value={name} matchWidth onChange={setName}
        placeholder={tr("web.plugins.which_placeholder")}
        options={names.map((value) => ({ value, label: value }))} />
    </div>}
    <div className="provider-form-actions">
      <button type="button" className="button sbtn" disabled={busy} onClick={close}>{tr("web.cancel")}</button>
      <button type="submit" className="button sbtn primary" disabled={!source.trim() || busy || (names.length > 0 && !name)}>
        {tr(busy ? "web.plugins.installing" : "web.plugins.install")}
      </button>
    </div>
  </form>;
}

function PluginItem({ plugin, busy, onOpen, onToggle, onUpdate, onRemove }: {
  plugin: PluginRow; busy: boolean;
  onOpen: () => void; onToggle: (enabled: boolean) => void; onUpdate: () => void; onRemove: () => void;
}) {
  const tr = useT();
  const items: MenuEntry[] = [];
  // A folder on this computer is used where it is, so there is nothing to fetch.
  if (plugin.commit) items.push({
    label: tr("web.plugins.update"), icon: <Icon name="download" size={14} />, disabled: busy, onSelect: onUpdate,
  }, "separator");
  items.push({ label: tr("web.plugins.remove"), icon: <Icon name="trash" size={14} />, danger: true, onSelect: onRemove });
  const limits = limitsOf(plugin, tr);
  return <ListingCard name={plugin.name} by={busy ? tr("web.plugins.installing") : versionAndSource(plugin, tr)}
    text={aboutInstalled(plugin, tr)} tags={<PartTags parts={partsOfRow(plugin)} />}
    off={!plugin.enabled} onOpen={onOpen}
    badge={limits.length > 0 && <Tag tone="warning" tip={limits.join("\n")}>{tr("web.plugins.partly")}</Tag>}
    side={<>
      <Switch label={tr("web.plugins.toggle", { name: plugin.name })} checked={plugin.enabled} disabled={busy} onChange={onToggle} />
      <MenuButton className="icon-button mcp-actions" header={plugin.name}
        label={tr("web.panel.actions_for", { name: plugin.name })} items={items}>
        <Icon name="dots" size={16} />
      </MenuButton>
    </>} />;
}

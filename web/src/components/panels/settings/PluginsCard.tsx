import { useState, type FormEvent } from "react";
import { useT } from "../../../i18n";
import type { PluginRow } from "../../../types";
import { confirmDialog } from "../../ui/dialogs";
import { Icon } from "../../ui/Icon";
import { isImeComposing } from "../../ui/keyboard";
import { MenuButton, type MenuEntry } from "../../ui/Menu";
import { Select } from "../../ui/Select";
import { Switch, Tabs, Tag } from "../capability";
import { Field } from "../shared";
import type { Entry, SectionContext } from "./entries";
import { PluginDialog } from "./PluginDialog";
import { PluginMarket } from "./PluginMarket";
import { limitsOf, partsOf, programText } from "./pluginText";
import type { PluginsState } from "./resources";
import { usePluginInstall, type PluginInstall } from "./usePluginInstall";

export function pluginEntries(ctx: SectionContext): Entry[] {
  const { tr } = ctx;
  const terms = [
    tr("web.settings.section.plugins"), "plugin",
    ...(ctx.plugins.data?.plugins ?? []).map((plugin) => `${plugin.name} ${plugin.description}`),
  ].join(" ");
  const changed = () => { ctx.plugins.reload(); ctx.skills.reload(); };
  return [{ id: "plugins", terms, node: <PluginsCard plugins={ctx.plugins} onChanged={changed} /> }];
}

type View = "installed" | "market";

export function PluginsCard({ plugins, onChanged }: { plugins: PluginsState; onChanged: () => void }) {
  const tr = useT();
  const install = usePluginInstall(onChanged);
  const [adding, setAdding] = useState(false);
  const [chosen, setChosen] = useState<View | null>(null);
  const rows = plugins.data?.plugins;
  if (!rows) return plugins.error ? <p className="settings-problem settings-gated" role="alert">{plugins.error}</p> : null;

  // Someone without plugins came to find one.
  const view = chosen ?? (rows.length ? "installed" : "market");
  const remove = async (plugin: PluginRow) => {
    const message = plugin.commit ? undefined : tr("web.plugins.remove_folder", { path: plugin.source });
    if (!await confirmDialog({ title: tr("web.plugins.remove_confirm", { name: plugin.name }), message, danger: true })) return;
    install.say("");
    if (await plugins.remove(plugin.name)) onChanged();
  };

  return <div className="mcp-card">
    <div className="mcp-toolbar">
      <p className="hint">{tr("web.plugins.intro")}</p>
      <button type="button" className="button sbtn" disabled={adding} onClick={() => { install.say(""); setAdding(true); }}>
        <Icon name="plus" size={14} />{tr("web.plugins.add")}
      </button>
    </div>
    {adding && <AddForm install={install} close={() => { install.say(""); setAdding(false); }} done={() => setAdding(false)} />}
    <Tabs<View> label={tr("web.settings.section.plugins")} value={view} onChange={setChosen} tabs={[
      { value: "installed", label: tr("web.plugins.tab_installed"), count: rows.length },
      { value: "market", label: tr("web.plugins.tab_market") },
    ]} />
    <div className="mcp-copy-status" role="status">{install.notice}</div>
    {install.error && !install.shown && <p className="settings-problem" role="alert">{install.error}</p>}
    {view === "market" && <PluginMarket install={install} installed={rows.map((plugin) => plugin.name).join(" ")} />}
    {view === "installed" && rows.length > 0 && <ul className="mcp-settings-list">
      {rows.map((plugin) => <PluginItem key={plugin.name} plugin={plugin} busy={install.busy === plugin.name}
        onToggle={(enabled) => { void plugins.toggle(plugin.name, enabled).then((ok) => { if (ok) onChanged(); }); }}
        onUpdate={() => { void install.update(plugin); }} onRemove={() => { void remove(plugin); }} />)}
    </ul>}
    {view === "installed" && !rows.length && <p className="rule-empty">{tr("web.plugins.none")}</p>}
    {install.shown && <PluginDialog shown={install.shown} install={install} />}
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

function PluginItem({ plugin, busy, onToggle, onUpdate, onRemove }: {
  plugin: PluginRow; busy: boolean; onToggle: (enabled: boolean) => void; onUpdate: () => void; onRemove: () => void;
}) {
  const tr = useT();
  const items: MenuEntry[] = [];
  // A folder on this computer is used where it is, so there is nothing to fetch.
  if (plugin.commit) items.push({
    label: tr("web.plugins.update"), icon: <Icon name="download" size={14} />, disabled: busy, onSelect: onUpdate,
  }, "separator");
  items.push({ label: tr("web.plugins.remove"), icon: <Icon name="trash" size={14} />, danger: true, onSelect: onRemove });
  const lists: Array<readonly [string, readonly string[]]> = [...partsOf(plugin)];
  if (plugin.programs.length) lists.push(["programs", plugin.programs.map((line) => programText(line, tr))]);
  return <li className={`mcp-server${plugin.enabled ? "" : " off"}`}>
    <div className="mcp-server-row">
      <span className="mcp-server-icon" aria-hidden="true"><Icon name="box" size={15} /></span>
      <div className="mcp-server-main">
        <div className="mcp-server-title">
          <code className="mcp-server-name">{plugin.name}</code>
          {plugin.version && <Tag>{plugin.version}</Tag>}
        </div>
        {plugin.description && <p className="hint">{plugin.description}</p>}
        <code className="mcp-server-target" title={plugin.source}>{busy ? tr("web.plugins.installing") : plugin.source}</code>
      </div>
      <div className="mcp-server-actions">
        <Switch label={tr("web.plugins.toggle", { name: plugin.name })} checked={plugin.enabled} disabled={busy} onChange={onToggle} />
        <MenuButton className="icon-button mcp-actions" header={plugin.name}
          label={tr("web.panel.actions_for", { name: plugin.name })} items={items}>
          <Icon name="dots" size={16} />
        </MenuButton>
      </div>
    </div>
    <div className="mcp-server-details">
      <details className="plugin-details">
        <summary>{tr("web.plugins.details")}</summary>
        <dl>{lists.map(([key, values]) => <div key={key}>
          <dt>{tr(`web.plugins.${key}`)}</dt>
          {values.map((value) => <dd key={value}><code>{value}</code></dd>)}
        </div>)}</dl>
      </details>
      {limitsOf(plugin, tr).map((line) => <span key={line} className="hint">{line}</span>)}
    </div>
  </li>;
}

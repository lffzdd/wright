import { useT } from "../../../i18n";
import type { PluginRow } from "../../../types";
import { Icon } from "../../ui/Icon";
import { Switch } from "../capability";
import { aboutInstalled, versionAndSource } from "../settings/knownMarkets";
import { ListingHead } from "../settings/ListingCard";
import { PluginDetails } from "../settings/PluginDrawer";

/** An installed plugin: what it brings, its switch, and the way to update or remove it. */
export function PluginPage({ plugin, busy, onToggle, onUpdate, onRemove }: {
  plugin: PluginRow; busy: boolean;
  onToggle: (enabled: boolean) => void; onUpdate: () => void; onRemove: () => void;
}) {
  const tr = useT();
  return <article className="plugin-page">
    <header>
      <ListingHead name={plugin.name} by={busy ? tr("web.plugins.installing") : versionAndSource(plugin, tr)} />
      {/* A folder on this computer is used where it is, so there is nothing to fetch. */}
      {plugin.commit && <button type="button" className="button sbtn" disabled={busy} onClick={onUpdate}>
        <Icon name="download" size={13} />{tr("web.plugins.update")}</button>}
      <button type="button" className="button sbtn danger" disabled={busy} onClick={onRemove}>{tr("web.plugins.remove")}</button>
      <Switch label={tr("web.plugins.toggle", { name: plugin.name })} checked={plugin.enabled} disabled={busy} onChange={onToggle} />
    </header>
    <p>{aboutInstalled(plugin, tr)}</p>
    <PluginDetails plugin={plugin} runs={plugin.programs} />
  </article>;
}

import { useMemo } from "react";
import { useT } from "../../../i18n";
import type { McpServerRow, PluginRow } from "../../../types";
import { HelpTip } from "../../ui/Drawer";
import { Icon } from "../../ui/Icon";
import { Tag } from "../capability";
import { RowTip } from "./fields";
import { KNOWN_MCP } from "./knownMcp";
import { isLocal, sameServer, whereItIs, type McpListing } from "./mcpListing";
import { ListingCard } from "./ListingCard";
import { useMcpRegistry } from "./useMcpRegistry";

const FEW = 4;

/** Well-known servers, and what the public registry finds. ``onAll``: only a few of them, and the way to the rest. */
export function McpListings({ query, servers, plugins, onAdd, onAll }: {
  query: string; servers: McpServerRow[]; plugins: PluginRow[];
  onAdd: (listing: McpListing) => void; onAll?: () => void;
}) {
  const tr = useT();
  const registry = useMcpRegistry(query);
  const known = useMemo(() => {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    return KNOWN_MCP.map((listing) => ({ ...listing, description: tr(`web.mcp.known.${listing.id}`) }))
      .filter((listing) => words.every((word) =>
        `${listing.title} ${listing.publisher} ${listing.description}`.toLowerCase().includes(word)));
  }, [query, tr]);
  const others = registry.servers.filter((listing) => !KNOWN_MCP.some((item) => sameServer(item, listing)));
  const rows = (listings: McpListing[]) => <ul className="listing-grid">
    {listings.map((listing) => <ListingRow key={listing.id} listing={listing} onAdd={() => onAdd(listing)}
      here={whereItIs(listing, servers, plugins)} />)}
  </ul>;
  return <>
    {known.length > 0 && <section>
      <div className="plugin-market-title"><h3>{tr("web.mcp.common")}<RowTip text={tr("web.mcp.common.hint")} /></h3>
        {onAll && <button type="button" className="text-button" onClick={onAll}>{tr("web.mcp.show_more")}</button>}</div>
      {rows(onAll ? known.slice(0, FEW) : known)}
    </section>}
    {registry.asked && <section>
      <div className="plugin-market-title mcp-registry-title">
        <h3>{tr("web.mcp.registry_results")}</h3>
        <HelpTip text={tr("web.mcp.registry_hint")} />
      </div>
      {registry.busy && <p className="hint" role="status">{tr("web.mcp.searching")}</p>}
      {registry.error && <p className="settings-problem" role="alert">{registry.error}</p>}
      {others.length > 0 && rows(others)}
      {!registry.busy && !registry.error && !others.length && <p className="rule-empty">{tr("web.mcp.no_results")}</p>}
    </section>}
  </>;
}

const HERE = { added: "web.mcp.already_added", plugin: "web.mcp.already_in_plugin" } as const;

function ListingRow({ listing, here, onAdd }: { listing: McpListing; here: "added" | "plugin" | null; onAdd: () => void }) {
  const tr = useT();
  const kind = isLocal(listing) ? "local" : "remote";
  return <ListingCard name={listing.title} by={listing.publisher} text={listing.description}
    onOpen={here ? undefined : onAdd}
    tags={<span className="listing-tag" data-tip={tr(`web.mcp.${kind}_hint`)}>
      <Icon name={kind === "local" ? "terminal" : "globe"} size={13} />{tr(`web.mcp.${kind}`)}</span>}
    side={here ? <Tag tone="ok">{tr(HERE[here])}</Tag>
      : <button type="button" className="button sbtn" aria-label={tr("web.mcp.add_title", { name: listing.title })}
        onClick={onAdd}>{tr("web.mcp.add_this")}</button>} />;
}

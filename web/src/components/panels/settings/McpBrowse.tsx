import { useMemo, useState } from "react";
import { useT } from "../../../i18n";
import type { McpServerRow, PluginRow } from "../../../types";
import { HelpTip } from "../../ui/Drawer";
import { Icon } from "../../ui/Icon";
import { SearchBox } from "../../ui/SearchBox";
import { KNOWN_MCP } from "./knownMcp";
import { isLocal, sameServer, whereItIs, type McpListing } from "./mcpListing";
import { LetterTile } from "./PluginTile";
import { useMcpRegistry } from "./useMcpRegistry";

/** A short list of well-known servers, and a search of the public registry. */
export function McpBrowse({ servers, plugins, onAdd }: {
  servers: McpServerRow[]; plugins: PluginRow[]; onAdd: (listing: McpListing) => void;
}) {
  const tr = useT();
  const [query, setQuery] = useState("");
  const registry = useMcpRegistry(query);
  const known = useMemo(() => {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    return KNOWN_MCP.map((listing) => ({ ...listing, description: tr(`web.mcp.known.${listing.id}`) }))
      .filter((listing) => words.every((word) =>
        `${listing.title} ${listing.publisher} ${listing.description}`.toLowerCase().includes(word)));
  }, [query, tr]);
  const others = registry.servers.filter((listing) => !KNOWN_MCP.some((item) => sameServer(item, listing)));
  const rows = (listings: McpListing[]) => <ul className="mcp-settings-list">
    {listings.map((listing) => <ListingRow key={listing.id} listing={listing} onAdd={() => onAdd(listing)}
      here={whereItIs(listing, servers, plugins)} />)}
  </ul>;
  return <div className="plugin-market">
    <div className="plugin-market-bar">
      <SearchBox label={tr("web.mcp.search")} value={query} onChange={setQuery} />
    </div>
    {known.length > 0 && <section>
      <div className="plugin-market-title"><h3>{tr("web.mcp.common")}</h3></div>
      {rows(known)}
    </section>}
    {registry.asked && <section>
      <div className="plugin-market-title mcp-registry-title">
        <h3>{tr(known.length ? "web.mcp.registry_others" : "web.mcp.registry_results")}</h3>
        <HelpTip text={tr("web.mcp.registry_hint")} />
      </div>
      {registry.busy && <p className="hint" role="status">{tr("web.mcp.searching")}</p>}
      {registry.error && <p className="settings-problem" role="alert">{registry.error}</p>}
      {others.length > 0 && rows(others)}
      {!registry.busy && !registry.error && !others.length && <p className="rule-empty">{tr("web.mcp.no_results")}</p>}
    </section>}
  </div>;
}

const HERE = { added: "web.mcp.already_added", plugin: "web.mcp.already_in_plugin" } as const;

function ListingRow({ listing, here, onAdd }: { listing: McpListing; here: "added" | "plugin" | null; onAdd: () => void }) {
  const tr = useT();
  const kind = isLocal(listing) ? "local" : "remote";
  return <li className="mcp-server">
    <div className="mcp-server-row">
      <LetterTile name={listing.title} />
      <div className="mcp-server-main">
        <div className="mcp-server-title">
          <b className="mcp-listing-name">{listing.title}</b><span className="hint mcp-listing-by">{listing.publisher}</span>
        </div>
        <p className="hint plugin-one-line" title={listing.description}>{listing.description}</p>
      </div>
      <div className="mcp-server-actions">
        <span className="hint mcp-listing-kind" data-tip={tr(`web.mcp.${kind}_hint`)}>
          <Icon name={isLocal(listing) ? "terminal" : "globe"} size={13} /><span>{tr(`web.mcp.${kind}`)}</span></span>
        {here ? <button type="button" className="button sbtn" disabled>{tr(HERE[here])}</button>
          : <button type="button" className="button sbtn" aria-label={tr("web.mcp.add_title", { name: listing.title })}
            onClick={onAdd}>{tr("web.mcp.add_this")}</button>}
      </div>
    </div>
  </li>;
}

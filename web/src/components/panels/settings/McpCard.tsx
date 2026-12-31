import { useCopyFeedback } from "../../../app/useCopyFeedback";
import { useT } from "../../../i18n";
import type { McpServerRow, PluginRow } from "../../../types";
import { confirmDialog } from "../../ui/dialogs";
import { Icon } from "../../ui/Icon";
import { toolGroups } from "./blocks/ToolGroups";
import type { BlocksState } from "./blocks/useBlocks";
import type { SavedServer } from "./McpForm";
import { McpServerCard, type LiveMcp } from "./McpServerCard";
import type { McpConfigState } from "./resources";

/** A server that was just saved, to be tried out at once. */
export type AddedServer = SavedServer & { nonce: number };

/** MCP servers from the user and project configuration files, and those that plugins bring. */
export function McpCard({ mcp, live, plugins, blocks, added, onOpen, onOpenPlugin }: {
  mcp: McpConfigState; live?: LiveMcp; plugins: PluginRow[]; blocks: BlocksState; added?: AddedServer;
  onOpen: (server: McpServerRow) => void; onOpenPlugin: (name: string) => void;
}) {
  const tr = useT();
  const { status: copyStatus, copy } = useCopyFeedback(1800);
  const view = mcp.data;
  if (!view) return mcp.error ? <p className="settings-problem settings-gated" role="alert">{mcp.error}</p> : null;
  const brought = plugins.filter((plugin) => plugin.enabled)
    .flatMap((plugin) => plugin.mcp_servers.map((name) => ({ name, plugin: plugin.name })));
  const count = view.servers.length + brought.length;
  const remove = async (server: McpServerRow) => {
    if (!await confirmDialog({ title: tr("web.mcp.remove_confirm", { name: server.name }), danger: true })) return;
    await mcp.remove(server.scope, server.name);
  };
  return <div className="mcp-card">
    {Object.values(view.files).map((file) => file?.error && <div key={file.path} className="settings-problem" role="alert">
      <code>{file.path}</code>
      <div>{file.error}</div>
    </div>)}
    <div className="mcp-copy-status" role="status">
      {copyStatus !== "idle" && tr(copyStatus === "copied" ? "web.copied" : "web.mcp.copy_failed")}
    </div>
    {count > 0 && <ul className="mcp-settings-list">
      {view.servers.map((server) => <McpServerCard
        key={JSON.stringify([server.scope, server.name, server.transport, server.url, server.command, server.args])}
        server={server} live={live} check={mcp.check} setEnabled={mcp.setEnabled}
        autoCheckNonce={added?.scope === server.scope && added.name === server.name ? added.nonce : 0}
        configPath={server.file ?? view.files[server.scope]?.path} approve={mcp.approve}
        onEdit={() => onOpen(server)} onRemove={() => { remove(server).catch(() => undefined); }}
        onCopyPath={(path) => { void copy(path); }} />)}
      {brought.map((server) => <li key={`${server.plugin}/${server.name}`} className="mcp-server">
        <div className="mcp-server-row">
          <span className="mcp-server-icon" aria-hidden="true"><Icon name="plug" size={15} /></span>
          <div className="mcp-server-main">
            <button type="button" className="mcp-server-name" onClick={() => onOpenPlugin(server.plugin)}>{server.name}</button>
            <span className="hint">{tr("web.mcp.from_plugin", { name: server.plugin })}</span>
          </div>
          <Icon name="chevron" size={13} />
        </div>
      </li>)}
    </ul>}
    {!count && <p className="rule-empty">{tr("web.mcp.none")}</p>}
    {toolGroups({ tr, blocks }, (id) => id === "mcp")}
  </div>;
}

import { useState } from "react";
import { useCopyFeedback } from "../../../app/useCopyFeedback";
import { useT } from "../../../i18n";
import type { McpServerRow, PluginRow, SecretPlace } from "../../../types";
import { confirmDialog } from "../../ui/dialogs";
import { Icon } from "../../ui/Icon";
import { Tabs } from "../capability";
import { McpAddDrawer } from "./McpAddDrawer";
import { McpBrowse } from "./McpBrowse";
import { McpForm, type SavedServer } from "./McpForm";
import type { McpListing } from "./mcpListing";
import { McpServerCard, type LiveMcp } from "./McpServerCard";
import type { McpConfigState } from "./resources";

type View = "added" | "browse";

/** MCP servers from the user and project configuration files, and a place to find more. */
export function McpCard({ mcp, hasProject, live, plugins, keysGoTo, openPlugins }: {
  mcp: McpConfigState; hasProject: boolean; live?: LiveMcp; plugins: PluginRow[]; keysGoTo?: SecretPlace;
  openPlugins: () => void;
}) {
  const tr = useT();
  const [chosen, setChosen] = useState<View | null>(null);
  const [editing, setEditing] = useState<McpServerRow | "new" | null>(null);
  const [adding, setAdding] = useState<McpListing | null>(null);
  const [autoCheck, setAutoCheck] = useState<(SavedServer & { nonce: number }) | null>(null);
  const { status: copyStatus, copy } = useCopyFeedback(1800);
  const view = mcp.data;
  if (!view) return mcp.error ? <p className="settings-problem settings-gated" role="alert">{mcp.error}</p> : null;
  const brought = plugins.filter((plugin) => plugin.enabled)
    .flatMap((plugin) => plugin.mcp_servers.map((name) => ({ name, plugin: plugin.name })));
  const count = view.servers.length + brought.length;
  // Someone without servers came to find one.
  const tab = chosen ?? (count ? "added" : "browse");
  const remove = async (server: McpServerRow) => {
    if (!await confirmDialog({ title: tr("web.mcp.remove_confirm", { name: server.name }), danger: true })) return;
    await mcp.remove(server.scope, server.name);
  };
  const saved = (server: SavedServer) => {
    setChosen("added");
    setAutoCheck((prev) => ({ ...server, nonce: (prev?.nonce ?? 0) + 1 }));
  };
  const doneEditing = (server?: SavedServer) => {
    setEditing(null);
    if (server) saved(server);
  };
  return <div className="mcp-card">
    <div className="mcp-toolbar tabbed">
      <Tabs<View> label={tr("web.mcp.title")} value={tab} onChange={setChosen} tabs={[
        { value: "added", label: tr("web.mcp.tab_added"), count },
        { value: "browse", label: tr("web.mcp.tab_browse") },
      ]} />
      <button type="button" className="button sbtn" disabled={editing !== null}
        onClick={() => { setChosen("added"); setEditing("new"); }}>
        <Icon name="plus" size={14} />{tr("web.mcp.add")}
      </button>
    </div>
    {Object.values(view.files).map((file) => file?.error && <div key={file.path} className="settings-problem" role="alert">
      <code>{file.path}</code>
      <div>{file.error}</div>
    </div>)}
    <div className="mcp-copy-status" role="status">
      {copyStatus !== "idle" && tr(copyStatus === "copied" ? "web.copied" : "web.mcp.copy_failed")}
    </div>
    {tab === "browse" && <McpBrowse servers={view.servers} plugins={plugins} onAdd={setAdding} />}
    {tab === "added" && editing && <McpForm key={editing === "new" ? "new" : `${editing.scope}-${editing.name}`}
      server={editing === "new" ? null : editing} hasProject={hasProject} mcp={mcp} onDone={doneEditing} />}
    {tab === "added" && count > 0 && <ul className="mcp-settings-list">
      {view.servers.map((server) => <McpServerCard
        key={JSON.stringify([server.scope, server.name, server.transport, server.url, server.command, server.args])}
        server={server} live={live} check={mcp.check} setEnabled={mcp.setEnabled}
        autoCheckNonce={autoCheck?.scope === server.scope && autoCheck.name === server.name ? autoCheck.nonce : 0}
        configPath={server.file ?? view.files[server.scope]?.path} approve={mcp.approve}
        onEdit={() => setEditing(server)} onRemove={() => { remove(server).catch(() => undefined); }}
        onCopyPath={(path) => { void copy(path); }} />)}
      {brought.map((server) => <li key={`${server.plugin}/${server.name}`} className="mcp-server">
        <div className="mcp-server-row">
          <span className="mcp-server-icon" aria-hidden="true"><Icon name="plug" size={15} /></span>
          <div className="mcp-server-main">
            <code className="mcp-server-name">{server.name}</code>
            <span className="hint">{tr("web.mcp.from_plugin", { name: server.plugin })}</span>
          </div>
          <div className="mcp-server-actions">
            <button type="button" className="text-button" onClick={openPlugins}>{tr("web.mcp.open_plugins")}</button>
          </div>
        </div>
      </li>)}
    </ul>}
    {tab === "added" && !count && !editing && <p className="rule-empty">{tr("web.mcp.none")}</p>}
    {adding && <McpAddDrawer listing={adding} mcp={mcp} keysGoTo={keysGoTo} onClose={() => setAdding(null)}
      onAdded={(name) => { setAdding(null); saved({ scope: "user", name }); }} />}
  </div>;
}

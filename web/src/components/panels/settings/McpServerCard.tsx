import { useEffect, useRef, useState } from "react";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import type { McpServerRow, McpServerView } from "../../../types";
import { Icon } from "../../ui/Icon";
import { MenuButton, type MenuEntry } from "../../ui/Menu";
import { Switch, Tag } from "../capability";
import type { McpConfigState } from "./resources";

export type LiveMcp = { id: string; servers: McpServerView[] };

const MCP_STATUS_TONE: Record<string, string> = {
  connected: "ok",
  auth_required: "warning",
  failed: "danger",
  checking: "busy",
  connecting: "busy",
  disconnected: "warning",
};

const MCP_DOWN = new Set(["failed", "auth_required", "disconnected"]);

/** Shorten standalone absolute paths for the card preview only. */
function shortCommandPart(value: string, index: number): string {
  if (!/^(?:\/|[A-Za-z]:[\\/]|\\\\)/.test(value)) return value;
  const parts = value.split(/[\\/]/).filter(Boolean);
  if (index === 0) return parts.at(-1) ?? value;
  if (parts.length <= 2) return value;
  const separator = value.includes("\\") ? "\\" : "/";
  return ["…", ...parts.slice(-2)].join(separator);
}

export function McpServerCard({
  server, live, check, setEnabled, autoCheckNonce, configPath, approve, onEdit, onRemove, onCopyPath,
}: {
  server: McpServerRow; live?: LiveMcp; check: McpConfigState["check"]; setEnabled: McpConfigState["setEnabled"];
  autoCheckNonce: number; configPath?: string; approve: McpConfigState["approve"];
  onEdit: () => void; onRemove: () => void; onCopyPath: (path: string) => void;
}) {
  const tr = useT();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Awaited<ReturnType<typeof check>> | null>(null);
  const [error, setError] = useState("");
  const eligible = server.active && !server.shadowed && !server.problem;
  const configEnabled = server.enabled !== false;
  const sessionServer = eligible ? live?.servers.find((item) => item.name === server.name) : undefined;
  const remote = server.transport === "http" || server.transport === "sse";
  const run = async (work: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };
  const connect = (authenticate: boolean) => {
    void run(async () => {
      setResult(null);
      const checked = await check(server.scope, server.name, authenticate);
      setResult(checked);
      // The check used its own connection; the open session still holds the one that failed.
      if (live && checked.status === "connected" && sessionServer && MCP_DOWN.has(sessionServer.status)) {
        await api.reconnectMcpServer(live.id, server.name);
      }
    });
  };
  const connectRef = useRef(connect);
  connectRef.current = connect;
  const lastAutoCheck = useRef(0);
  useEffect(() => {
    if (!autoCheckNonce || autoCheckNonce === lastAutoCheck.current) return;
    lastAutoCheck.current = autoCheckNonce;
    if (eligible && configEnabled) connectRef.current(false);
  }, [autoCheckNonce, eligible, configEnabled]);

  const answer = (approved: boolean) => {
    void run(async () => {
      if (!await approve(server.name, approved) || !live) return;
      // The open session has it waiting too; there it connects at once.
      const waiting = live.servers.some((item) => item.name === server.name && item.status === "untrusted");
      if (waiting) await api.trustMcpServer(live.id, server.name, approved);
    });
  };

  const toggleEnabled = (enabled: boolean) => {
    void run(async () => {
      const ok = await setEnabled(server.scope, server.name, enabled);
      if (!ok) return;
      setResult(null);
      if (sessionServer?.toggleable && live) {
        await api.setMcpServer(live.id, server.name, enabled);
      }
    });
  };

  let state = result?.status ?? sessionServer?.status ?? "unchecked";
  if (server.problem || (!result && !sessionServer && error)) state = "failed";
  else if (server.shadowed) state = "shadowed";
  else if (!server.active) state = server.approval === "rejected" ? "rejected" : "untrusted";
  else if (!configEnabled) state = "disabled_config";
  if (busy) state = "checking";
  const off = state === "disabled" || state === "disabled_config";
  const tone = MCP_STATUS_TONE[state] ?? "neutral";
  const showAuth = eligible && configEnabled && state === "auth_required" && remote;
  const showRetry = eligible && configEnabled && (state === "failed" || (state === "auth_required" && !remote));
  const count = result?.tool_count ?? sessionServer?.tool_count ?? 0;
  const rawError = server.problem || (configEnabled ? (result?.error || sessionServer?.error || error) : undefined);
  let reason: string | undefined;
  if (state === "failed") reason = rawError || undefined;
  else if (state === "auth_required") reason = tr("web.mcp.connection.auth_hint");
  const statusTitle = rawError || reason || undefined;
  const command = [server.command, ...server.args];
  const target = server.url || command.join(" ");
  const targetLabel = server.url || command.map(shortCommandPart).join(" ");
  const stored = [...server.env, ...server.headers];
  const items: MenuEntry[] = [];
  if (eligible && configEnabled) {
    items.push({
      label: tr(state === "connected" ? "web.mcp.reconnect" : "web.mcp.retry"),
      icon: <Icon name="retry" size={14} />,
      disabled: busy,
      onSelect: () => connect(false),
    });
  }
  if (eligible && configEnabled && remote) {
    items.push({
      label: tr("web.mcp.oauth"),
      icon: <Icon name="key" size={14} />,
      disabled: busy,
      onSelect: () => connect(true),
    });
  }
  items.push({ label: tr("web.mcp.edit"), icon: <Icon name="edit" size={14} />, onSelect: onEdit });
  if (configPath) items.push({
    label: tr("web.mcp.copy_config_path"), hint: configPath, icon: <Icon name="copy" size={14} />,
    onSelect: () => onCopyPath(configPath),
  });
  items.push("separator", {
    label: tr("web.mcp.remove"), icon: <Icon name="trash" size={14} />, danger: true, onSelect: onRemove,
  });
  const checked = configEnabled && sessionServer?.status !== "disabled";
  const extraError = error && error !== reason ? error : "";
  return <li className={`mcp-server${off ? " off" : ""}`}>
    <div className="mcp-server-row">
      <span className="mcp-server-icon" aria-hidden="true"><Icon name="plug" size={15} /></span>
      <div className="mcp-server-main">
        <div className="mcp-server-title">
          <code className="mcp-server-name">{server.name}</code>
          <Tag>{server.transport}</Tag>
          {server.scope === "project" && <Tag tone="accent">{tr("web.permissions.scope.project")}</Tag>}
        </div>
        <div className={`mcp-server-status ${tone}`} role="status">
          <span className={`prov-dot ${tone}`} aria-hidden="true" />
          <span title={statusTitle}>
            {tr(`web.mcp.connection.${state}`, { count })}{reason && ` · ${reason}`}
          </span>
        </div>
        <code className="mcp-server-target" title={target}>{targetLabel}</code>
      </div>
      <div className="mcp-server-actions">
        {state === "untrusted" && <button type="button" className="button sbtn" disabled={busy}
          onClick={() => answer(false)}>{tr("web.mcp.refuse")}</button>}
        {!server.active && !busy && <button type="button" className="button sbtn"
          onClick={() => answer(true)}>{tr("web.mcp.approve")}</button>}
        {showAuth && <button type="button" className="button sbtn" disabled={busy}
          onClick={() => connect(true)}>{tr("web.mcp.authorize")}</button>}
        {showRetry && <button type="button" className="button sbtn" disabled={busy} onClick={() => connect(false)}>
          <Icon name="retry" size={12} />{tr("web.retry")}
        </button>}
        {eligible && <Switch label={tr("web.mcp.toggle", { name: server.name })}
          checked={checked} disabled={busy} onChange={toggleEnabled} />}
        <MenuButton className="icon-button mcp-actions" header={server.name}
          label={tr("web.panel.actions_for", { name: server.name })} items={items}>
          <Icon name="dots" size={16} />
        </MenuButton>
      </div>
    </div>
    {(stored.length > 0 || extraError) && <div className="mcp-server-details">
      {stored.length > 0 && <span className="hint">{tr("web.mcp.stored_values", { names: stored.join(", ") })}</span>}
      {extraError && <p className="settings-problem" role="alert">{extraError}</p>}
    </div>}
  </li>;
}

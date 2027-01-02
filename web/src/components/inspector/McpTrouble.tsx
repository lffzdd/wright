import { useState } from "react";
import { useT } from "../../i18n";
import type { McpServerView } from "../../types";

const ADVICE = new Set([
  "config", "command_not_found", "exited", "timeout", "unreachable", "auth_required", "protocol", "lost",
]);
const BROKEN: Record<string, string> = { failed: "web.mcp.failed", auth_required: "web.mcp.auth_required" };

/** MCP servers that cannot be used, why, and what to do about it. With none, nothing. */
export function McpTrouble({ servers, onReconnect }: {
  servers: McpServerView[];
  onReconnect?: (name: string) => Promise<unknown>;
}) {
  const tr = useT();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const broken = servers.filter(({ status }) => status in BROKEN);
  if (!broken.length) return null;
  const reconnect = async (name: string) => {
    setBusy(name); setError("");
    try { await onReconnect?.(name); }
    catch (caught) { setError(caught instanceof Error ? caught.message : String(caught)); }
    finally { setBusy(""); }
  };
  return <section className="ctx-section ctx-mcp">
    <div className="section-label"><span>{tr("web.mcp.title")}</span></div>
    {error && <p className="form-error" role="alert">{error}</p>}
    <ul className="mcp-list">
      {broken.map(({ name, status, reason, error: why }) => <li key={name} className="mcp-item">
        <div className={`mcp-row ${status}`}>
          <span className="status-dot" aria-hidden="true" />
          <span className="mcp-row-body"><span className="mono">{name}</span> <span className="muted">{tr(BROKEN[status])}</span></span>
          {/* Correcting the file needs a new session, so a wrong entry gets advice but no button. */}
          {onReconnect && reason !== "config" && <button type="button" className="text-button" disabled={Boolean(busy)}
            aria-label={tr("web.mcp.reconnect_name", { name })}
            onClick={() => void reconnect(name)}>{tr("web.mcp.reconnect")}</button>}
        </div>
        {(why || reason) && <div className="mcp-row-detail">
          {why && <p className="mcp-row-error">{why}</p>}
          {reason && ADVICE.has(reason) && <p>{tr(`web.mcp.advice.${reason}`)}</p>}
        </div>}
      </li>)}
    </ul>
  </section>;
}

import { formatTokens } from "../../numbers";
import { ListMagnifyingGlass } from "@phosphor-icons/react";
import { useEffect, useState } from "react";
import { useT } from "../../i18n";
import type { McpServerView, SkillView } from "../../types";

const MCP_STATES: Record<string, string> = {
  auth_required: "web.mcp.auth_required",
  failed: "web.mcp.failed",
  connecting: "web.mcp.connecting",
  disconnected: "web.mcp.disconnected",
  untrusted: "web.mcp.untrusted",
};
const MCP_ADVICE = new Set([
  "config", "command_not_found", "exited", "timeout", "unreachable", "auth_required", "protocol", "lost",
]);
const MCP_BROKEN = new Set(["failed", "auth_required"]);

function McpSummary({ server, onShow }: { server: McpServerView; onShow?: (name: string) => void }) {
  const tr = useT();
  const state = MCP_STATES[server.status];
  const meta = [
    // A server that never connected has no tools to count.
    server.tool_count || !state ? tr(server.tool_count === 1 ? "web.mcp.tools_one" : "web.mcp.tools", { count: server.tool_count }) : "",
    server.tokens ? `~${formatTokens(server.tokens)}` : "",
    state ? tr(state) : "",
  ].filter(Boolean).join(" · ");
  const text = <><span className="mono">{server.name}</span> <span className="muted">{meta}</span></>;
  if (!onShow || server.status !== "connected" || !server.tokens) return <span className="mcp-row-body">{text}</span>;
  return <button type="button" className="mcp-row-body mcp-row-show"
    title={tr("web.mcp.show_tools", { name: server.name })} onClick={() => onShow(server.name)}>
    {text}<ListMagnifyingGlass size={12} className="mcp-row-show-icon" aria-hidden="true" />
  </button>;
}

/** Why a server is not usable and what to do about it; tools that were left out of a usable one. */
function McpDetail({ server }: { server: McpServerView }) {
  const tr = useT();
  const broken = MCP_BROKEN.has(server.status);
  const advice = broken && server.reason && MCP_ADVICE.has(server.reason) ? tr(`web.mcp.advice.${server.reason}`) : "";
  const error = broken ? server.error : "";
  const notes = server.notes ?? [];
  if (!error && !advice && !notes.length) return null;
  return <div className="mcp-row-detail">
    {error && <p className="mcp-row-error">{error}</p>}
    {advice && <p>{advice}</p>}
    {notes.map((note) => <p key={note}>{note}</p>)}
  </div>;
}

/** Configured MCP servers and what each one's tool definitions cost in context. */
export function McpSection({ servers, onToggle, onReconnect, onTrust, onShow }: {
  servers: McpServerView[];
  onToggle?: (name: string, enabled: boolean) => Promise<unknown>;
  onReconnect?: (name: string) => Promise<unknown>;
  onTrust?: (name: string) => Promise<unknown>;
  /** Opens the full request at the server's tool definitions; read-only. */
  onShow?: (name: string) => void;
}) {
  const tr = useT();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  // Servers in use: connected and not turned off for this conversation.
  const active = servers.filter((server) => server.status === "connected").length;
  const change = async (name: string, work: () => Promise<unknown>) => {
    if (busy) return;
    setBusy(name); setError("");
    try { await work(); }
    catch (caught) { setError(caught instanceof Error ? caught.message : String(caught)); }
    finally { setBusy(""); }
  };
  // Correcting the file needs a new session, so a wrong entry gets advice but no button.
  const canReconnect = (server: McpServerView) => Boolean(onReconnect) && server.reason !== "config"
    && (MCP_BROKEN.has(server.status) || server.status === "disconnected");
  return <section className="ctx-section ctx-mcp">
    <div className="section-label"><span>{tr("web.mcp.title")}</span><span className="section-count">{active}/{servers.length}</span></div>
    {error && <p className="form-error" role="alert">{error}</p>}
    <ul className="mcp-list">
      {servers.map((server) => <li key={server.name} className="mcp-item">
        <div className={`mcp-row ${server.status}`} title={server.error || server.summary || undefined}>
          <span className="status-dot" aria-hidden="true" />
          <McpSummary server={server} onShow={onShow} />
          {canReconnect(server) && <button type="button" className="text-button" disabled={Boolean(busy)}
            aria-label={tr("web.mcp.reconnect_name", { name: server.name })}
            onClick={() => void change(server.name, () => onReconnect!(server.name))}>{tr("web.mcp.reconnect")}</button>}
          {server.status === "untrusted" && onTrust && <button type="button" className="text-button" disabled={Boolean(busy)}
            aria-label={tr("web.mcp.approve_name", { name: server.name })}
            onClick={() => void change(server.name, () => onTrust(server.name))}>{tr("web.mcp.approve")}</button>}
          {server.toggleable && onToggle ? <button type="button" role="switch" className="switch" aria-checked={server.status !== "disabled"}
            aria-label={tr("web.mcp.toggle", { name: server.name })} disabled={Boolean(busy)} title={tr("web.mcp.toggle_hint")}
            onClick={() => void change(server.name, () => onToggle(server.name, server.status === "disabled"))}><span /></button> : null}
        </div>
        <McpDetail server={server} />
      </li>)}
    </ul>
  </section>;
}

/** Skills on disk with a switch each; off ones leave the catalog from the next request. */
export function SkillsSection({ load, onToggle, loaded }: {
  load: () => Promise<SkillView[]>;
  onToggle?: (id: string, enabled: boolean) => Promise<SkillView[]>;
  /** Skills whose body a load_skill call already put in the conversation. */
  loaded: Set<string>;
}) {
  const tr = useT();
  const [skills, setSkills] = useState<SkillView[]>([]);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    load().then((rows) => { if (current) setSkills(rows); }).catch(() => undefined);
    return () => { current = false; };
  }, [load]);
  if (!skills.length) return null;
  const toggle = async (skill: SkillView) => {
    if (!onToggle || busy) return;
    setBusy(skill.id); setError("");
    try { setSkills(await onToggle(skill.id, !skill.enabled)); }
    catch (caught) { setError(caught instanceof Error ? caught.message : String(caught)); }
    finally { setBusy(""); }
  };
  return <section className="ctx-section ctx-mcp ctx-skills">
    <div className="section-label"><span>{tr("web.skills.title")}</span><span className="section-count">{skills.filter((skill) => skill.enabled).length}/{skills.length}</span></div>
    {error && <p className="form-error" role="alert">{error}</p>}
    <ul className="mcp-list">
      {skills.map((skill) => <li key={skill.id} className={`mcp-row ${skill.enabled ? "connected" : "disabled"}`} title={skill.description}>
        <span className="status-dot" aria-hidden="true" />
        <span className="mcp-row-body"><span className="mono">{skill.id}</span>{!skill.enabled && loaded.has(skill.id) ? <> <span className="muted">{tr("web.skills.off_loaded")}</span></> : null}</span>
        {onToggle ? <button type="button" role="switch" className="switch" aria-checked={skill.enabled}
          aria-label={tr("web.skills.toggle", { name: skill.id })} disabled={Boolean(busy)} title={tr("web.skills.toggle_hint")}
          onClick={() => void toggle(skill)}><span /></button> : null}
      </li>)}
    </ul>
  </section>;
}

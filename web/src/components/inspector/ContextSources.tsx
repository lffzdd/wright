import { ListMagnifyingGlass } from "@phosphor-icons/react";
import { useEffect, useState } from "react";
import { useT } from "../../i18n";
import type { McpServerView, SkillView } from "../../types";
import { compact } from "./ContextDetail";

const MCP_PROBLEMS: Record<string, string> = { auth_required: "web.mcp.auth_required", failed: "web.mcp.failed" };

/** Configured MCP servers and what each one's tool definitions cost in context. */
export function McpSection({ servers, onToggle, onShow }: {
  servers: McpServerView[];
  onToggle?: (name: string, enabled: boolean) => Promise<unknown>;
  /** Opens the full request at the server's tool definitions; read-only. */
  onShow?: (name: string) => void;
}) {
  const tr = useT();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  // Servers in use: connected and not turned off for this conversation.
  const active = servers.filter((server) => server.status === "connected").length;
  const toggle = async (server: McpServerView) => {
    if (!onToggle || busy) return;
    setBusy(server.name); setError("");
    try { await onToggle(server.name, server.status === "disabled"); }
    catch (caught) { setError(caught instanceof Error ? caught.message : String(caught)); }
    finally { setBusy(""); }
  };
  return <section className="ctx-section ctx-mcp">
    <div className="section-label"><span>{tr("web.mcp.title")}</span><span className="section-count">{active}/{servers.length}</span></div>
    {error && <p className="form-error" role="alert">{error}</p>}
    <ul className="mcp-list">
      {servers.map((server) => {
        const problem = MCP_PROBLEMS[server.status];
        const meta = [
          tr(server.tool_count === 1 ? "web.mcp.tools_one" : "web.mcp.tools", { count: server.tool_count }),
          server.tokens ? `~${compact.format(server.tokens)}` : "",
          problem ? tr(problem) : "",
        ].filter(Boolean).join(" · ");
        return <li key={server.name} className={`mcp-row ${server.status}`} title={server.error ?? undefined}>
          <span className="status-dot" aria-hidden="true" />
          {onShow && server.status === "connected" && server.tokens
            ? <button type="button" className="mcp-row-body mcp-row-show" title={tr("web.mcp.show_tools", { name: server.name })} onClick={() => onShow(server.name)}>
              <span className="mono">{server.name}</span> <span className="muted">{meta}</span><ListMagnifyingGlass size={12} className="mcp-row-show-icon" aria-hidden="true" />
            </button>
            : <span className="mcp-row-body"><span className="mono">{server.name}</span> <span className="muted">{meta}</span></span>}
          {server.toggleable && onToggle ? <button type="button" role="switch" className="switch" aria-checked={server.status !== "disabled"}
            aria-label={tr("web.mcp.toggle", { name: server.name })} disabled={Boolean(busy)} title={tr("web.mcp.toggle_hint")}
            onClick={() => void toggle(server)}><span /></button> : null}
        </li>;
      })}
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

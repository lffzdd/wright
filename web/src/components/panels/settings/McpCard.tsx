import { Icon } from "../../ui/Icon";
import { api } from "../../../api";
import { useState, type FormEvent } from "react";
import { useT } from "../../../i18n";
import type { McpServerForm, McpServerRow, McpServerView, McpTransport, SettingScope } from "../../../types";
import { confirmDialog } from "../../ui/dialogs";
import { MenuButton } from "../../ui/Menu";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { Switch, Tag } from "../capability";
import { Field } from "../shared";
import type { McpConfigState } from "./resources";

/** MCP servers in the user and project files. Connection status lives in each session's inspector. */
export function McpCard({ mcp, hasProject, live }: {
  mcp: McpConfigState;
  hasProject: boolean;
  live?: { id: string; servers: McpServerView[] };
}) {
  const tr = useT();
  const [editing, setEditing] = useState<McpServerRow | "new" | null>(null);
  const view = mcp.data;
  if (!view) return mcp.error ? <p className="settings-problem settings-gated" role="alert">{mcp.error}</p> : null;
  const remove = async (server: McpServerRow) => {
    if (!await confirmDialog({ title: tr("web.mcp.remove_confirm", { name: server.name }), danger: true })) return;
    await mcp.remove(server.scope, server.name);
  };
  const fileErrors = Object.values(view.files).flatMap((file) => file?.error ? [file.error] : []);
  return <div className="mcp-card">
    {fileErrors.map((error) => <p key={error} className="settings-problem" role="alert">{error}</p>)}
    {view.servers.length > 0 && <ul className="mcp-list">
      {view.servers.map((server) => <li key={`${server.scope}-${server.name}`} className="mcp-server">
        <div className="mcp-server-main">
          <span className="mcp-server-name">{server.name}</span>
          <Tag>{server.transport}</Tag>
          <Tag tone={server.scope === "project" ? "accent" : "neutral"}>{tr(`web.permissions.scope.${server.scope}`)}</Tag>
          {!server.active && <Tag tone="warning">{tr("web.mcp.untrusted")}</Tag>}
          {server.shadowed && <Tag>{tr("web.mcp.shadowed")}</Tag>}
        </div>
        <code className="mcp-server-target">{server.url || [server.command, ...server.args].join(" ")}</code>
        {[...server.env, ...server.headers].length > 0 && <span className="hint">{tr("web.mcp.stored_values", { names: [...server.env, ...server.headers].join(", ") })}</span>}
        {server.problem && <p className="settings-problem">{server.problem}</p>}
        {server.active && !server.shadowed && !server.problem && <McpConnection
          key={`${server.scope}:${server.name}:${server.url || server.command}`} server={server} check={mcp.check} live={live} />}
        <div className="mcp-server-menu">
          <MenuButton label={tr("web.panel.actions_for", { name: server.name })} items={[
            { label: tr("web.mcp.edit"), onSelect: () => setEditing(server) },
            { label: tr("web.mcp.remove"), danger: true, onSelect: () => { remove(server).catch(() => undefined); } },
          ]}><Icon name="dots" size={16} /></MenuButton>
        </div>
      </li>)}
    </ul>}
    {view.servers.length === 0 && !editing && <p className="hint settings-gated">{tr("web.mcp.none")}</p>}
    {editing
      ? <McpForm key={editing === "new" ? "new" : `${editing.scope}-${editing.name}`} server={editing === "new" ? null : editing}
        hasProject={hasProject} mcp={mcp} onDone={() => setEditing(null)} />
      : <div className="settings-card-foot">
        <button type="button" className="text-button entry-add" onClick={() => setEditing("new")}><Icon name="plus" size={12} />{tr("web.mcp.add")}</button>
        <span className="hint">{tr("web.mcp.status_hint")}</span>
      </div>}
  </div>;
}

function McpConnection({ server, check, live }: {
  server: McpServerRow; check: McpConfigState["check"]; live?: { id: string; servers: McpServerView[] };
}) {
  const tr = useT();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Awaited<ReturnType<typeof check>> | null>(null);
  const [error, setError] = useState("");
  const sessionServer = live?.servers.find((item) => item.name === server.name);
  const toggle = async (enabled: boolean) => {
    if (!live) return;
    setBusy(true);
    setError("");
    try {
      await api.setMcpServer(live.id, server.name, enabled);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };
  const connect = async (authenticate: boolean) => {
    setBusy(true);
    setError("");
    try {
      setResult(await check(server.scope, server.name, authenticate));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };
  return <div className="mcp-connection">
    {sessionServer && <span className="hint">
      {tr(`web.mcp.connection.${sessionServer.status}`, { count: sessionServer.tool_count })}
    </span>}
    {sessionServer?.toggleable && <Switch compact label={tr("web.mcp.toggle_session", { name: server.name })}
      checked={sessionServer.status !== "disabled"} disabled={busy} onChange={(value) => void toggle(value)} />}

    <button type="button" className="button sbtn" disabled={busy} onClick={() => void connect(false)}>
      {tr("web.mcp.retry")}
    </button>
    {(server.transport === "http" || server.transport === "sse") &&
      <button type="button" className="button sbtn" disabled={busy} onClick={() => void connect(true)}>
        {tr("web.mcp.oauth")}
      </button>}
    {busy && <span role="status" className="hint">{tr("web.mcp.connecting")}</span>}
    {error && <p className="settings-problem" role="alert">{error}</p>}
    {result && <div role="status" className="hint">
      {tr(`web.mcp.connection.${result.status}`, { count: result.tool_count })}
      <details><summary>{tr("web.mcp.logs")}</summary>
        <ul>{result.log.map((event) => <li key={event}>{tr(`web.mcp.connection.${event}`, {
          count: result.tool_count,
        })}</li>)}</ul>
      </details>
    </div>}
  </div>;
}

type Pair = { key: string; value: string; stored: boolean };

function pairsOf(names: string[]): Pair[] {
  return names.map((key) => ({ key, value: "", stored: true }));
}

/** Pairs back to the request: a stored value left blank is kept (null). */
function recordOf(pairs: Pair[]): Record<string, string | null> {
  const record: Record<string, string | null> = {};
  for (const pair of pairs) {
    const key = pair.key.trim();
    if (!key) continue;
    record[key] = pair.value === "" && pair.stored ? null : pair.value;
  }
  return record;
}

function storedNames(server: McpServerRow | null): string[] {
  if (!server) return [];
  return server.transport === "stdio" ? server.env : server.headers;
}

function McpForm({ server, hasProject, mcp, onDone }: {
  server: McpServerRow | null;
  hasProject: boolean;
  mcp: McpConfigState;
  onDone: () => void;
}) {
  const tr = useT();
  const [name, setName] = useState(server?.name ?? "");
  const [scope, setScope] = useState<SettingScope>(server?.scope ?? "user");
  const [transport, setTransport] = useState<McpTransport>(server && server.transport !== "unknown" ? server.transport : "stdio");
  const [target, setTarget] = useState(server ? (server.url || [server.command, ...server.args].join("\n")) : "");
  const [pairs, setPairs] = useState<Pair[]>(pairsOf(storedNames(server)));
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const lines = target.split("\n").map((line) => line.trim()).filter(Boolean);
    const form: McpServerForm = transport === "stdio"
      ? { scope, transport, command: lines[0] ?? "", args: lines.slice(1), env: recordOf(pairs) }
      : { scope, transport, url: lines[0] ?? "", headers: recordOf(pairs) };
    if (server && server.name !== name.trim()) form.previous = server.name;
    if (await mcp.save(name.trim(), form)) onDone();
  };
  const setPair = (index: number, patch: Partial<Pair>) => setPairs((current) => current.map(
    (pair, at) => at === index ? { ...pair, ...patch } : pair,
  ));
  return <form className="cap-form mcp-form" onSubmit={(event) => { submit(event).catch(() => undefined); }}>
    <Field label={tr("web.mcp.name")}><input value={name} spellCheck={false} onChange={(event) => setName(event.target.value)} autoFocus /></Field>
    {hasProject && !server && <div className="dialog-field"><span>{tr("web.mcp.file")}</span>
      <SegmentedControl<SettingScope> ariaLabel={tr("web.mcp.file")} value={scope} onChange={setScope}
        options={[{ value: "user", label: tr("web.permissions.scope.user") }, { value: "project", label: tr("web.permissions.scope.project") }]} />
    </div>}
    <div className="dialog-field"><span>{tr("web.mcp.transport")}</span>
      <SegmentedControl<McpTransport> ariaLabel={tr("web.mcp.transport")} value={transport} onChange={setTransport}
        options={[{ value: "stdio", label: "stdio" }, { value: "http", label: "HTTP" }, { value: "sse", label: "SSE" }]} />
    </div>
    <Field label={tr(transport === "stdio" ? "web.mcp.command" : "web.mcp.url")}>
      {transport === "stdio"
        ? <textarea className="mono" rows={3} value={target} spellCheck={false} placeholder={tr("web.mcp.command_placeholder")}
          onChange={(event) => setTarget(event.target.value)} />
        : <input className="mono-input" value={target} spellCheck={false} placeholder="https://" onChange={(event) => setTarget(event.target.value)} />}
    </Field>
    <div className="dialog-field"><span>{tr(transport === "stdio" ? "web.mcp.env" : "web.mcp.headers")}</span>
      <div className="mcp-pairs">
        {pairs.map((pair, index) => <div key={index} className="mcp-pair">
          <input className="mono-input" aria-label={tr("web.mcp.pair_name")} value={pair.key} spellCheck={false}
            onChange={(event) => setPair(index, { key: event.target.value, stored: false })} />
          <input className="mono-input" type="password" autoComplete="off" aria-label={tr("web.mcp.pair_value", { name: pair.key })}
            placeholder={pair.stored ? tr("web.mcp.keep_value") : ""} value={pair.value} onChange={(event) => setPair(index, { value: event.target.value })} />
          <button type="button" className="icon-button" aria-label={tr("web.entries.remove", { row: index + 1 })}
            onClick={() => setPairs((current) => current.filter((_, at) => at !== index))}><Icon name="x" size={12} /></button>
        </div>)}
        <button type="button" className="text-button entry-add" onClick={() => setPairs((current) => [...current, { key: "", value: "", stored: false }])}>
          <Icon name="plus" size={12} />{tr("web.mcp.add_pair")}
        </button>
      </div>
    </div>
    {scope === "project" && <p className="hint">{tr("web.mcp.project_note")}</p>}
    <div className="dialog-actions">
      <button type="button" className="button" onClick={onDone}>{tr("web.cancel")}</button>
      <button type="submit" className="button primary" disabled={!name.trim() || !target.trim()}>{tr("web.mcp.save")}</button>
    </div>
  </form>;
}

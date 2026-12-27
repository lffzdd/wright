import { Icon } from "../../ui/Icon";
import { api } from "../../../api";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useCopyFeedback } from "../../../app/useCopyFeedback";
import { useT } from "../../../i18n";
import type { McpServerForm, McpServerRow, McpServerView, McpTransport, SettingScope } from "../../../types";
import { confirmDialog } from "../../ui/dialogs";
import { isImeComposing } from "../../ui/keyboard";
import { MenuButton, type MenuEntry } from "../../ui/Menu";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { Select } from "../../ui/Select";
import { Switch, Tag } from "../capability";
import { Field } from "../shared";
import type { McpConfigState } from "./resources";

type LiveMcp = { id: string; servers: McpServerView[] };
type SavedServer = { scope: SettingScope; name: string };

/** MCP servers from the user and project configuration files. */
export function McpCard({ mcp, hasProject, live }: {
  mcp: McpConfigState; hasProject: boolean; live?: LiveMcp;
}) {
  const tr = useT();
  const [editing, setEditing] = useState<McpServerRow | "new" | null>(null);
  const [autoCheck, setAutoCheck] = useState<(SavedServer & { nonce: number }) | null>(null);
  const { status: copyStatus, copy } = useCopyFeedback(1800);
  const view = mcp.data;
  if (!view) return mcp.error ? <p className="settings-problem settings-gated" role="alert">{mcp.error}</p> : null;
  const remove = async (server: McpServerRow) => {
    if (!await confirmDialog({ title: tr("web.mcp.remove_confirm", { name: server.name }), danger: true })) return;
    await mcp.remove(server.scope, server.name);
  };
  const copyPath = (path: string) => { void copy(path); };
  const doneEditing = (saved?: SavedServer) => {
    setEditing(null);
    if (saved) setAutoCheck((prev) => ({ ...saved, nonce: (prev?.nonce ?? 0) + 1 }));
  };
  return <div className="mcp-card">
    <div className="mcp-toolbar">
      <p className="hint">{tr("web.mcp.intro")}</p>
      <button type="button" className="button sbtn" disabled={editing !== null} onClick={() => setEditing("new")}>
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
    {editing && <McpForm key={editing === "new" ? "new" : `${editing.scope}-${editing.name}`}
      server={editing === "new" ? null : editing} hasProject={hasProject} mcp={mcp} onDone={doneEditing} />}
    {view.servers.length ? <ul className="mcp-settings-list">
      {view.servers.map((server) => <McpServerCard
        key={JSON.stringify([server.scope, server.name, server.transport, server.url, server.command, server.args])}
        server={server} live={live} check={mcp.check} setEnabled={mcp.setEnabled}
        autoCheckNonce={autoCheck?.scope === server.scope && autoCheck.name === server.name ? autoCheck.nonce : 0}
        configPath={server.file ?? view.files[server.scope]?.path} approve={mcp.approve}
        onEdit={() => setEditing(server)} onRemove={() => { remove(server).catch(() => undefined); }}
        onCopyPath={(path) => { void copyPath(path); }} />)}
    </ul> : !editing && <p className="rule-empty">{tr("web.mcp.none")}</p>}
  </div>;
}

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

function McpServerCard({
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
  onDone: (saved?: SavedServer) => void;
}) {
  const tr = useT();
  const [name, setName] = useState(server?.name ?? "");
  const [scope, setScope] = useState<SettingScope>(server?.scope ?? "user");
  const [transport, setTransport] = useState<McpTransport>(server && server.transport !== "unknown" ? server.transport : "stdio");
  const [target, setTarget] = useState(server ? (server.url || [server.command, ...server.args].join("\n")) : "");
  const [pairs, setPairs] = useState<Pair[]>(pairsOf(storedNames(server)));
  const [pending, setPending] = useState(false);
  const switchTransport = (next: McpTransport) => {
    const wasStdio = transport === "stdio";
    const willBeStdio = next === "stdio";
    setTransport(next);
    if (wasStdio !== willBeStdio) {
      setTarget("");
      setPairs((current) => current.filter((pair) => !pair.stored));
    }
  };
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (pending) return;
    setPending(true);
    try {
      const lines = target.split("\n").map((line) => line.trim()).filter(Boolean);
      const trimmed = name.trim();
      const form: McpServerForm = transport === "stdio"
        ? { scope, transport, command: lines[0] ?? "", args: lines.slice(1), env: recordOf(pairs) }
        : { scope, transport, url: lines[0] ?? "", headers: recordOf(pairs) };
      if (server && server.name !== trimmed) form.previous = server.name;
      if (await mcp.save(trimmed, form)) onDone({ scope, name: trimmed });
    } finally {
      setPending(false);
    }
  };
  const setPair = (index: number, patch: Partial<Pair>) => setPairs((current) => current.map(
    (pair, at) => at === index ? { ...pair, ...patch } : pair,
  ));
  return <form className="mcp-form" aria-busy={pending} onSubmit={(event) => { submit(event).catch(() => undefined); }}
    onKeyDown={(event) => {
      if (isImeComposing(event) || event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      onDone();
    }}>
    <div className="provider-form-grid">
      <Field label={tr("web.mcp.name")}>
        <input className="mono-input" value={name} spellCheck={false} placeholder="my-server" disabled={pending}
          onChange={(event) => setName(event.target.value)} autoFocus />
      </Field>
      <div className="dialog-field"><span>{tr("web.mcp.transport")}</span>
        <Select className="field-select" ariaLabel={tr("web.mcp.transport")} value={transport} disabled={pending}
          align="end" matchWidth onChange={(value) => switchTransport(value as McpTransport)}
          options={[{ value: "stdio", label: "stdio" }, { value: "http", label: "HTTP" }, { value: "sse", label: "SSE" }]} />
      </div>
    </div>
    {hasProject && !server && <div className="dialog-field"><span>{tr("web.mcp.file")}</span>
      <SegmentedControl<SettingScope> ariaLabel={tr("web.mcp.file")} value={scope} onChange={setScope}
        options={[{ value: "user", label: tr("web.permissions.scope.user") }, { value: "project", label: tr("web.permissions.scope.project") }]} />
    </div>}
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
    <div className="provider-form-actions">
      <button type="button" className="button sbtn" disabled={pending} onClick={() => onDone()}>{tr("web.cancel")}</button>
      <button type="submit" className="button sbtn primary" disabled={pending || !name.trim() || !target.trim()}>{tr("web.mcp.save")}</button>
    </div>
  </form>;
}

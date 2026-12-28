import { useState, type FormEvent } from "react";
import { useT } from "../../../i18n";
import type { McpServerForm, McpServerRow, McpTransport, SettingScope } from "../../../types";
import { Icon } from "../../ui/Icon";
import { isImeComposing } from "../../ui/keyboard";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { Select } from "../../ui/Select";
import { Field } from "../shared";
import type { McpConfigState } from "./resources";

export type SavedServer = { scope: SettingScope; name: string };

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

/** Add or change a server by hand. */
export function McpForm({ server, hasProject, mcp, onDone }: {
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

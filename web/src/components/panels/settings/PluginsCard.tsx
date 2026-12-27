import { useState, type FormEvent } from "react";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import type { PluginOutcome, PluginRow } from "../../../types";
import { confirmDialog } from "../../ui/dialogs";
import { Icon } from "../../ui/Icon";
import { isImeComposing } from "../../ui/keyboard";
import { MenuButton, type MenuEntry } from "../../ui/Menu";
import { Select } from "../../ui/Select";
import { Switch, Tag } from "../capability";
import { Field } from "../shared";
import type { Entry, SectionContext } from "./entries";
import { messageOf, type PluginsState } from "./resources";

export function pluginEntries(ctx: SectionContext): Entry[] {
  const { tr } = ctx;
  const terms = [
    tr("web.settings.section.plugins"), "plugin",
    ...(ctx.plugins.data?.plugins ?? []).map((plugin) => `${plugin.name} ${plugin.description}`),
  ].join(" ");
  const changed = () => { ctx.plugins.reload(); ctx.skills.reload(); };
  return [{ id: "plugins", terms, node: <PluginsCard plugins={ctx.plugins} onChanged={changed} /> }];
}

/** One line of what a plugin starts; the line as sent is what the person agrees to, so only the display changes. */
function programText(line: string, tr: ReturnType<typeof useT>): string {
  const [, kind, name, what] = /^(MCP server|hook) ([^:]+): ([\s\S]*)$/.exec(line) ?? [];
  if (!kind) return line;
  return tr(kind === "hook" ? "web.plugins.program_hook" : "web.plugins.program_server", { name, what });
}

/** A plugin that runs programs outside the sandbox, waiting for a yes. */
type Question = { plugin: PluginRow; programs: string[]; update: boolean };

export function PluginsCard({ plugins, onChanged }: { plugins: PluginsState; onChanged: () => void }) {
  const tr = useT();
  const [adding, setAdding] = useState(false);
  const [source, setSource] = useState("");
  const [name, setName] = useState("");
  const [names, setNames] = useState<string[]>([]);
  const [question, setQuestion] = useState<Question | null>(null);
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const rows = plugins.data?.plugins;
  if (!rows) return plugins.error ? <p className="settings-problem settings-gated" role="alert">{plugins.error}</p> : null;

  const close = () => { setAdding(false); setSource(""); setName(""); setNames([]); setQuestion(null); setError(""); };
  const settle = (outcome: PluginOutcome, update: string) => {
    if (outcome.status === "choose") {
      setNames(outcome.names);
      setName("");
    } else if (outcome.status === "confirm") {
      setQuestion({ plugin: outcome.plugin, programs: outcome.programs, update: Boolean(update) });
    } else {
      close();
      setNotice(tr(`web.plugins.${outcome.status}`, { name: outcome.status === "current" ? update : outcome.plugin.name }));
      onChanged();
    }
  };
  /** `update` names the plugin to update; without one the form's source is installed. */
  const send = async (update: string, agreed: string[] = []) => {
    if (busy) return;
    setBusy(update || "install");
    setError("");
    setNotice("");
    try {
      settle(update
        ? await api.updatePlugin(update, agreed)
        : await api.installPlugin({ source: source.trim(), name, agreed }), update);
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setBusy("");
    }
  };
  const remove = async (plugin: PluginRow) => {
    const message = plugin.commit ? undefined : tr("web.plugins.remove_folder", { path: plugin.source });
    if (!await confirmDialog({ title: tr("web.plugins.remove_confirm", { name: plugin.name }), message, danger: true })) return;
    setNotice("");
    if (await plugins.remove(plugin.name)) onChanged();
  };
  const submit = (event: FormEvent) => { event.preventDefault(); void send(""); };
  const changeSource = (value: string) => { setSource(value); setNames([]); setName(""); };

  return <div className="mcp-card">
    <div className="mcp-toolbar">
      <p className="hint">{tr("web.plugins.intro")}</p>
      <button type="button" className="button sbtn" disabled={adding || Boolean(question)} onClick={() => { setNotice(""); setAdding(true); }}>
        <Icon name="plus" size={14} />{tr("web.plugins.add")}
      </button>
    </div>
    <div className="mcp-copy-status" role="status">{notice}</div>
    {adding && !question && <form className="mcp-form" onSubmit={submit} onKeyDown={(event) => {
      if (isImeComposing(event)) return;
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
    }}>
      <Field label={tr("web.plugins.source")}>
        <input className="mono-input" value={source} spellCheck={false} autoFocus disabled={Boolean(busy)}
          placeholder={tr("web.plugins.source_placeholder")} onChange={(event) => changeSource(event.target.value)}
          onKeyDown={(event) => { if (isImeComposing(event) && event.key === "Enter") event.preventDefault(); }} />
      </Field>
      {names.length > 0 && <div className="dialog-field"><span>{tr("web.plugins.which")}</span>
        <Select className="field-select" ariaLabel={tr("web.plugins.which")} value={name} matchWidth onChange={setName}
          placeholder={tr("web.plugins.which_placeholder")}
          options={names.map((value) => ({ value, label: value }))} />
      </div>}
      <div className="provider-form-actions">
        <button type="button" className="button sbtn" disabled={Boolean(busy)} onClick={close}>{tr("web.cancel")}</button>
        <button type="submit" className="button sbtn primary"
          disabled={!source.trim() || Boolean(busy) || (names.length > 0 && !name)}>
          {tr(busy ? "web.plugins.installing" : "web.plugins.install")}
        </button>
      </div>
    </form>}
    {question && <div className="mcp-form" role="group" aria-label={tr("web.plugins.trust", { name: question.plugin.name })}
      onKeyDown={(event) => {
        if (isImeComposing(event) || event.key !== "Escape") return;
        event.preventDefault(); event.stopPropagation(); close();
      }}>
      <b>{tr("web.plugins.trust", { name: question.plugin.name })}</b>
      {question.plugin.description && <p className="hint">{question.plugin.description}</p>}
      <p className="hint">{tr("web.plugins.trust_hint")}</p>
      <ul className="plugin-programs">{question.programs.map((line) => <li key={line}><code>{programText(line, tr)}</code></li>)}</ul>
      <div className="provider-form-actions">
        <button type="button" className="button sbtn" disabled={Boolean(busy)} onClick={close}>{tr("web.cancel")}</button>
        <button type="button" className="button sbtn primary" disabled={Boolean(busy)}
          onClick={() => { void send(question.update ? question.plugin.name : "", question.programs); }}>
          {busy ? tr("web.plugins.installing") : tr(`web.plugins.trust_${question.update ? "update" : "install"}`)}
        </button>
      </div>
    </div>}
    {error && <p className="settings-problem" role="alert">{error}</p>}
    {rows.length ? <ul className="mcp-settings-list">
      {rows.map((plugin) => <PluginItem key={plugin.name} plugin={plugin} busy={busy === plugin.name}
        onToggle={(enabled) => { void plugins.toggle(plugin.name, enabled).then((ok) => { if (ok) onChanged(); }); }}
        onUpdate={() => { void send(plugin.name); }} onRemove={() => { void remove(plugin); }} />)}
    </ul> : !adding && <p className="rule-empty">{tr("web.plugins.none")}</p>}
  </div>;
}

function PluginItem({ plugin, busy, onToggle, onUpdate, onRemove }: {
  plugin: PluginRow; busy: boolean; onToggle: (enabled: boolean) => void; onUpdate: () => void; onRemove: () => void;
}) {
  const tr = useT();
  const items: MenuEntry[] = [];
  // A folder on this computer is used where it is, so there is nothing to fetch.
  if (plugin.commit) items.push({
    label: tr("web.plugins.update"), icon: <Icon name="download" size={14} />, disabled: busy, onSelect: onUpdate,
  }, "separator");
  items.push({ label: tr("web.plugins.remove"), icon: <Icon name="trash" size={14} />, danger: true, onSelect: onRemove });
  const lists = [
    ["skills", plugin.skills.map((id) => `/${id}`)], ["agents", plugin.agents],
    ["servers", plugin.mcp_servers], ["language_servers", plugin.language_servers], ["programs", plugin.programs],
  ] as const;
  return <li className={`mcp-server${plugin.enabled ? "" : " off"}`}>
    <div className="mcp-server-row">
      <span className="mcp-server-icon" aria-hidden="true"><Icon name="box" size={15} /></span>
      <div className="mcp-server-main">
        <div className="mcp-server-title">
          <code className="mcp-server-name">{plugin.name}</code>
          {plugin.version && <Tag>{plugin.version}</Tag>}
        </div>
        {plugin.description && <p className="hint">{plugin.description}</p>}
        <code className="mcp-server-target" title={plugin.source}>{busy ? tr("web.plugins.installing") : plugin.source}</code>
      </div>
      <div className="mcp-server-actions">
        <Switch label={tr("web.plugins.toggle", { name: plugin.name })} checked={plugin.enabled} disabled={busy} onChange={onToggle} />
        <MenuButton className="icon-button mcp-actions" header={plugin.name}
          label={tr("web.panel.actions_for", { name: plugin.name })} items={items}>
          <Icon name="dots" size={16} />
        </MenuButton>
      </div>
    </div>
    <div className="mcp-server-details">
      <details className="plugin-details">
        <summary>{tr("web.plugins.details")}</summary>
        <dl>{lists.map(([key, values]) => values.length > 0 && <div key={key}>
          <dt>{tr(`web.plugins.${key}`)}</dt>
          {values.map((value) => <dd key={value}><code>{key === "programs" ? programText(value, tr) : value}</code></dd>)}
        </div>)}</dl>
      </details>
      {plugin.unsupported_hooks.map((reason) => <span key={reason} className="hint">{tr("web.plugins.unsupported_hook", { reason })}</span>)}
      {plugin.problems.map((reason) => <span key={reason} className="hint">{tr("web.plugins.unused", { reason })}</span>)}
    </div>
  </li>;
}

import { useState, type FormEvent } from "react";
import { useT } from "../../../i18n";
import type { McpInput, SecretPlace } from "../../../types";
import { Drawer } from "../../ui/Drawer";
import { Icon } from "../../ui/Icon";
import { Select } from "../../ui/Select";
import { Field } from "../shared";
import { ListingHead } from "./ListingCard";
import { formFor, isKept, isLocal, nameFor, type McpListing } from "./mcpListing";
import type { McpConfigState } from "./resources";

const FORM = "mcp-add-form";

/** What adding a server means, and what it needs from the person. */
export function McpAddDrawer({ listing, mcp, keysGoTo, onClose, onAdded }: {
  listing: McpListing; mcp: McpConfigState; keysGoTo?: SecretPlace;
  onClose: () => void; onAdded: (name: string) => void;
}) {
  const tr = useT();
  const [name, setName] = useState(() => nameFor(listing));
  const [answers, setAnswers] = useState(() => listing.inputs.map((item) => item.default));
  const [pending, setPending] = useState(false);
  const form = formFor(listing, answers);
  const trimmed = name.trim();
  // Saving would replace the other one.
  const taken = mcp.data?.servers.some((server) => server.scope === "user" && server.name === trimmed);
  const missing = listing.inputs.some((item, index) => item.required && !answers[index].trim());
  const what = isLocal(listing) ? [listing.command, ...listing.args.flat()].join(" ") : listing.url;
  const shown = what.replace(/\{\{(\d+)\}\}/g, (_, index: string) => `<${listing.inputs[Number(index)].name}>`);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (pending || missing || taken || !trimmed) return;
    setPending(true);
    void mcp.save(trimmed, form).then((ok) => {
      if (ok) onAdded(trimmed);
      else setPending(false);
    });
  };
  const by = [listing.publisher, tr(isLocal(listing) ? "web.mcp.local" : "web.mcp.remote")].filter(Boolean).join(" · ");
  const keeps = listing.inputs.some((_, index) => isKept(listing, index));
  const footer = <>
    <div className="drawer-links">
      {listing.website && <a className="text-button" href={listing.website} target="_blank" rel="noreferrer">
        <Icon name="external" size={12} />{tr("web.plugins.homepage")}</a>}
    </div>
    <button type="button" className="button" onClick={onClose}>{tr("web.cancel")}</button>
    <button type="submit" form={FORM} className="button primary" disabled={pending || missing || taken || !trimmed}>
      {tr("web.mcp.add_this")}</button>
  </>;
  return <Drawer title={tr("web.mcp.add_title", { name: listing.title })} head={<ListingHead name={listing.title} by={by} />}
    onClose={onClose} className="plugin-drawer" footer={footer}>
    <p>{listing.description}</p>
    <div className="plugin-programs">
      <Icon name="alert" size={15} />
      <div><b>{tr(isLocal(listing) ? "web.mcp.will_run" : "web.mcp.will_connect")}</b><code>{shown}</code></div>
    </div>
    <form id={FORM} className="mcp-add-form" aria-busy={pending} onSubmit={submit}>
      {listing.inputs.map((item, index) => <InputField key={index} item={item} value={answers[index]} disabled={pending}
        onChange={(value) => setAnswers((current) => current.map((old, at) => (at === index ? value : old)))} />)}
      {keeps && <p className="hint">{tr(keysGoTo === "file" ? "web.mcp.key_in_file" : "web.mcp.key_in_keychain")}</p>}
      {!listing.inputs.length && <p className="hint">{tr("web.mcp.no_inputs")}</p>}
      <Field label={tr("web.mcp.name")}>
        <input className="mono-input" value={name} spellCheck={false} disabled={pending} onChange={(event) => setName(event.target.value)} />
      </Field>
      {taken && <p className="settings-problem" role="alert">{tr("web.mcp.name_taken")}</p>}
    </form>
  </Drawer>;
}

function InputField({ item, value, disabled, onChange }: {
  item: McpInput; value: string; disabled: boolean; onChange: (value: string) => void;
}) {
  const tr = useT();
  // Those of the well-known servers are translated; the registry has names and texts of its own.
  const own = tr(`web.mcp.input.${item.name}`);
  const known = own !== `web.mcp.input.${item.name}`;
  const label = known ? own : item.name;
  const title = item.required ? label : tr("web.mcp.optional", { name: label });
  const hint = known ? tr(`web.mcp.input.${item.name}_hint`) : item.description;
  if (item.choices.length) return <div className="dialog-field"><span>{title}</span>
    <Select className="field-select" ariaLabel={title} value={value} matchWidth disabled={disabled} onChange={onChange}
      options={item.choices.map((choice) => ({ value: choice, label: choice }))} />
    {hint && <span className="hint">{hint}</span>}
  </div>;
  return <Field label={title}>
    <input className="mono-input" type={item.secret ? "password" : "text"} autoComplete="off" spellCheck={false}
      value={value} disabled={disabled} onChange={(event) => onChange(event.target.value)} />
    {hint && <span className="hint">{hint}</span>}
  </Field>;
}

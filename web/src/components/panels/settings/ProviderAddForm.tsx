import { useState, type FormEvent } from "react";
import { useT } from "../../../i18n";
import type { ProviderForm, ProviderProtocol, ProviderTemplate } from "../../../types";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { Select } from "../../ui/Select";
import { Field } from "../shared";

const CUSTOM = "custom";
const PROTOCOLS: ProviderProtocol[] = ["auto", "chat", "responses", "messages"];

/** Add a provider from a template, or any OpenAI- or Anthropic-compatible endpoint. */
export function ProviderAddForm({ templates, onAdd, onCancel }: {
  templates: ProviderTemplate[];
  onAdd: (form: ProviderForm) => Promise<void>;
  onCancel: () => void;
}) {
  const tr = useT();
  const [choice, setChoice] = useState(templates[0]?.id ?? CUSTOM);
  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [protocol, setProtocol] = useState<ProviderProtocol>("auto");
  const [needsKey, setNeedsKey] = useState(true);
  const template = templates.find((item) => item.id === choice);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    await onAdd(template
      ? { template: template.id }
      : { name: name.trim(), base_url: baseUrl.trim(), protocol, needs_key: needsKey });
  };
  const options = [
    ...templates.map((item) => ({ value: item.id, label: item.name, hint: item.base_url ?? "" })),
    { value: CUSTOM, label: tr("web.providers.custom"), hint: tr("web.providers.custom_hint") },
  ];
  return <form className="cap-form provider-form" onSubmit={(event) => { submit(event).catch(() => undefined); }}>
    <div className="dialog-field"><span>{tr("web.providers.kind")}</span>
      <Select value={choice} options={options} onChange={setChoice} ariaLabel={tr("web.providers.kind")} wide />
    </div>
    {template
      ? <p className="hint">{tr(template.key_env ? "web.providers.template_hint" : "web.providers.template_no_key", {
        url: template.base_url ?? "", key: template.key_env,
      })}</p>
      : <>
        <Field label={tr("web.providers.name")}>
          <input value={name} spellCheck={false} placeholder={tr("web.providers.name_placeholder")} autoFocus onChange={(event) => setName(event.target.value)} />
        </Field>
        <Field label={tr("web.providers.base_url")}>
          <input className="mono-input" value={baseUrl} spellCheck={false} placeholder="https://…/v1"
            onChange={(event) => setBaseUrl(event.target.value)} />
        </Field>
        <div className="dialog-field"><span>{tr("web.providers.protocol")}</span>
          <SegmentedControl<ProviderProtocol> ariaLabel={tr("web.providers.protocol")} value={protocol} onChange={setProtocol}
            options={PROTOCOLS.map((value) => ({ value, label: tr(`web.providers.protocol.${value}`) }))} />
        </div>
        <label className="provider-check">
          <input type="checkbox" checked={needsKey} onChange={(event) => setNeedsKey(event.target.checked)} />
          <span>{tr("web.providers.needs_key")}</span>
        </label>
      </>}
    <div className="dialog-actions">
      <button type="button" className="button" onClick={onCancel}>{tr("web.cancel")}</button>
      <button type="submit" className="button primary" disabled={!template && (!name.trim() || !baseUrl.trim())}>
        {tr("web.providers.add_save")}
      </button>
    </div>
  </form>;
}

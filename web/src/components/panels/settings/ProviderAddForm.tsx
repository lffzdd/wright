import { useState, type FormEvent } from "react";
import { useT } from "../../../i18n";
import type { ProviderForm, ProviderProtocol, ProviderTemplate } from "../../../types";
import { isImeComposing } from "../../ui/keyboard";
import { Select } from "../../ui/Select";
import { Field } from "../shared";

const CUSTOM = "custom";
const PROTOCOLS: ProviderProtocol[] = ["auto", "chat", "responses", "messages"];

export function ProviderAddForm({ templates, onAdd, onCancel }: {
  templates: ProviderTemplate[];
  onAdd: (form: ProviderForm, key: string) => Promise<void>;
  onCancel: () => void;
}) {
  const tr = useT();
  const [choice, setChoice] = useState(CUSTOM);
  const [draft, setDraft] = useState({ name: "", baseUrl: "", protocol: "auto" as ProviderProtocol, key: "" });
  const [needsKey, setNeedsKey] = useState(false);
  const [pending, setPending] = useState(false);
  const [invalidUrl, setInvalidUrl] = useState(false);
  const template = templates.find((item) => item.id === choice);
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (pending) return;
    let form: ProviderForm;
    if (template) {
      form = { template: template.id };
    } else {
      const baseUrl = draft.baseUrl.trim();
      if (!/^https?:\/\//i.test(baseUrl)) {
        setInvalidUrl(true);
        event.currentTarget.querySelector<HTMLInputElement>("input[type=url]")?.focus();
        return;
      }
      form = {
        name: draft.name.trim(), base_url: baseUrl, protocol: draft.protocol,
        needs_key: needsKey || Boolean(draft.key.trim()),
      };
    }
    setPending(true);
    try {
      await onAdd(form, template ? "" : draft.key.trim());
    } finally {
      setPending(false);
    }
  };
  return <form className="provider-form" aria-busy={pending} onSubmit={(event) => { void submit(event); }}
    onKeyDown={(event) => {
      if (isImeComposing(event) || event.key !== "Escape") return;
      event.preventDefault(); event.stopPropagation(); onCancel();
    }}>
    {templates.length > 0 && <div className="dialog-field"><span>{tr("web.providers.kind")}</span>
      <Select className="field-select" value={choice} ariaLabel={tr("web.providers.kind")} onChange={setChoice}
        disabled={pending} matchWidth options={[
          { value: CUSTOM, label: tr("web.providers.custom") },
          ...templates.map(({ id, name, base_url }) => ({ value: id, label: name, hint: base_url ?? "" })),
        ]} />
    </div>}
    {template
      ? <p className="hint">{tr(template.key_env ? "web.providers.template_hint" : "web.providers.template_no_key", {
        url: template.base_url ?? "", key: template.key_env,
      })}</p>
      : <>
        <div className="provider-form-grid">
          <Field label={tr("web.providers.name")}>
            <input value={draft.name} autoFocus required maxLength={60}
              placeholder={tr("web.providers.name_placeholder")}
              onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
          </Field>
          <div className="dialog-field"><span>{tr("web.providers.protocol")}</span>
            <Select className="field-select" value={draft.protocol} ariaLabel={tr("web.providers.protocol")}
              disabled={pending} align="end" matchWidth
              onChange={(protocol) => setDraft({ ...draft, protocol: protocol as ProviderProtocol })}
              options={PROTOCOLS.map((value) => ({ value, label: tr(`web.providers.protocol.${value}`) }))} />
          </div>
        </div>
        <Field label={tr("web.providers.base_url")}>
          <input className={`mono-input${invalidUrl ? " bad" : ""}`} type="url" required
            value={draft.baseUrl} spellCheck={false} placeholder="https://llm.example.com/v1"
            aria-invalid={invalidUrl} onChange={(event) => {
              setInvalidUrl(false);
              setDraft({ ...draft, baseUrl: event.target.value });
            }} />
        </Field>
        {invalidUrl && <p className="settings-problem">{tr("web.providers.invalid_url")}</p>}
        <Field label={tr("web.providers.api_key")}>
          <span className="provider-form-hint">{tr("web.providers.optional_key")}</span>
          <input className="mono-input" type="password" autoComplete="off" spellCheck={false}
            placeholder="sk-…" value={draft.key} onChange={(event) => setDraft({ ...draft, key: event.target.value })} />
        </Field>
        {!draft.key.trim() && <label className="provider-check">
          <input type="checkbox" checked={needsKey} onChange={(event) => setNeedsKey(event.target.checked)} />
          <span>{tr("web.providers.key_later")}</span>
        </label>}
      </>}
    <div className="provider-form-actions">
      <span className="hint">{tr("web.providers.add_fetch")}</span>
      <button type="button" className="button sbtn" disabled={pending} onClick={onCancel}>{tr("web.cancel")}</button>
      <button type="submit" className="button sbtn primary"
        disabled={pending || (!template && (!draft.name.trim() || !draft.baseUrl.trim()))}>
        {tr(pending ? "web.providers.connecting" : "web.providers.add_save")}
      </button>
    </div>
  </form>;
}

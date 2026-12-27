import { formatTokens } from "../../../numbers";
import { useState, type FormEvent } from "react";
import { useT } from "../../../i18n";
import type { CatalogModelInfo, ModelCapability, ModelOverview, ProviderStatus, RuntimeSetting } from "../../../types";
import { Icon, type IconName } from "../../ui/Icon";
import { isImeComposing } from "../../ui/keyboard";
import { Switch, Tag } from "../capability";
import { relativeTime } from "../memory/labels";
import { formatUsd } from "./fields";
import { MODEL_ROLES, resolveCatalogModel } from "./modelCatalog";
import { display } from "./useRuntimeSettings";

const CAP_ICON: Record<ModelCapability, IconName> = {
  vision: "eye",
  tools: "terminal",
  reasoning: "sparkle",
};

export type Availability = { disabled: string[]; locked: boolean; save: (next: string[]) => Promise<void> };

export function modelRef(model: CatalogModelInfo): string {
  return `${model.provider}/${model.name}`;
}

export function isModelOn(model: CatalogModelInfo): boolean {
  return model.enabled !== false;
}

export function ProviderModels({
  provider, models, overview, roles, availability, checking, onManualModels,
}: {
  provider: ProviderStatus; models: CatalogModelInfo[];
  overview?: ModelOverview; roles: RuntimeSetting[];
  availability: Availability; checking: boolean;
  onManualModels: (ids: string[]) => Promise<ProviderStatus | undefined>;
}) {
  const tr = useT();
  const [query, setQuery] = useState("");
  const [lastModel, setLastModel] = useState(false);
  const [manualPending, setManualPending] = useState(false);
  const ids = provider.manual_models ?? [];
  const saveManual = async (next: string[]) => {
    if (manualPending) return false;
    setManualPending(true);
    try {
      return Boolean(await onManualModels(next));
    } finally {
      setManualPending(false);
    }
  };
  const { disabled, locked, save } = availability;
  const on = models.filter(isModelOn).length;
  const needle = query.trim().toLowerCase();
  const shown = models.length > 5 && needle
    ? models.filter((model) => [model.name, model.ref].some((text) => text?.toLowerCase().includes(needle)))
    : models;
  const setModels = (targets: CatalogModelInfo[], enabled: boolean) => {
    const refs = new Set(targets.map((model) => modelRef(model).toLowerCase()));
    const ready = new Set(overview?.providers.filter((item) => item.status === "ready").map((item) => item.id));
    const next = disabled.filter((ref) => !refs.has(ref.toLowerCase()));
    if (!enabled) next.push(...targets.map(modelRef));
    if (!enabled && !(overview?.models ?? models).some((model) =>
      ready.has(model.provider) && isModelOn(model) && !refs.has(modelRef(model).toLowerCase()))) {
      setLastModel(true);
      return;
    }
    setLastModel(false);
    void save(next);
  };

  if (checking) return <p className="prov-empty" role="status">{tr("web.providers.checking")}</p>;
  if (provider.status !== "ready") {
    const hint = provider.needs_base_url && !provider.base_url
      ? "web.providers.needs_endpoint_hint"
      : "web.providers.models_empty";
    return provider.status === "key_refused" ? null : <p className="prov-empty">{tr(hint)}</p>;
  }

  const assigned = roles.flatMap((setting) => {
    if (!MODEL_ROLES.includes(setting.key)) return [];
    const model = resolveCatalogModel(overview, display(setting.value));
    return model ? [{ ref: modelRef(model), label: tr(`web.setting.${setting.key}`) }] : [];
  });
  const local = provider.id === "ollama";
  const hasManual = shown.some((model) => ids.includes(model.name));
  return <div className="prov-models-section">
    {models.length > 0 ? <>
      <div className="prov-models-h">
        <span>{tr("web.providers.models")}</span>
        <span className="prov-models-count">{tr("web.providers.models_on", { on })}</span>
        {models.length > 5 && <label className="prov-models-search">
          <Icon name="search" size={12} />
          <input type="search" value={query} aria-label={tr("web.settings.model_search")}
            placeholder={tr("web.settings.model_search")} onChange={(event) => setQuery(event.target.value)} />
        </label>}
        <span className="prov-models-actions">
          <button type="button" className="text-button" disabled={locked || shown.every(isModelOn)}
            onClick={() => setModels(shown, true)}>{tr("web.providers.enable_all")}</button>
          <button type="button" className="text-button" disabled={locked || !shown.some(isModelOn)}
            onClick={() => setModels(shown, false)}>{tr("web.providers.disable_all")}</button>
        </span>
      </div>
      {lastModel && <p className="settings-problem" role="alert">{tr("web.providers.last_model")}</p>}
      <ul className="prov-models">
        {shown.length === 0 && <li className="prov-models-empty">{tr("web.providers.no_matching_models")}</li>}
        {shown.map((model) => {
          const enabled = isModelOn(model);
          const ref = modelRef(model);
          const manual = ids.includes(model.name);
          return <li key={ref} className={`prov-model${enabled ? "" : " off"}${hasManual ? "" : " no-remove"}`}>
            <Switch compact label={tr("web.providers.toggle_model", { name: model.name })} checked={enabled}
              disabled={locked} onChange={(next) => setModels([model], next)} />
            <div className="prov-model-main">
              <div className="prov-model-name" title={model.name}>
                <span>{model.name}</span>
                {model.preset && <Tag>{tr("web.providers.preset")}</Tag>}
                {assigned.filter((item) => item.ref === ref).map(({ label }) => <Tag key={label} tone="accent">{label}</Tag>)}
              </div>
              <div className="prov-model-id" title={ref}>{ref}</div>
            </div>
            <span className="mr-caps">
              {(model.capabilities ?? []).map((cap) => {
                const label = tr(`web.providers.cap.${cap}`);
                return <span key={cap} className="cap" data-tip={label} aria-label={label}>
                  <Icon name={CAP_ICON[cap]} size={12} />
                </span>;
              })}
            </span>
            <span className="prov-model-ctx" title={tr("web.context.window")}>
              {model.context_window ? formatTokens(model.context_window) : "—"}
            </span>
            <span className="prov-model-price" title={tr("web.providers.price_units")}>
              {model.price ? `${formatUsd(model.price.input)} / ${formatUsd(model.price.output)}` : "—"}
            </span>
            {hasManual && (manual
              ? <button type="button" className="icon-button prov-model-remove" disabled={manualPending}
                aria-label={tr("web.models.remove", { name: model.name })}
                onClick={() => { void saveManual(ids.filter((id) => id !== model.name)); }}>
                <Icon name="x" size={12} />
              </button>
              : <span aria-hidden="true" />)}
          </li>;
        })}
      </ul>
    </> : <p className="prov-empty">{tr(local ? "web.providers.ollama_empty" : "web.providers.no_models")}</p>}
    {local
      ? <p className="prov-kv-hint prov-models-local">{tr("web.providers.ollama_models_hint")}</p>
      : <ManualModelForm models={models} pending={manualPending} onAdd={(id) => saveManual([...ids, id])} />}
    <ModelsFoot provider={provider} />
  </div>;
}

function ManualModelForm({ models, pending, onAdd }: {
  models: CatalogModelInfo[]; pending: boolean; onAdd: (id: string) => Promise<boolean>;
}) {
  const tr = useT();
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const id = draft.trim();
    if (!id || /\s/.test(id) || models.some((model) => model.name.toLowerCase() === id.toLowerCase())) {
      setError(tr(!id || /\s/.test(id) ? "web.providers.invalid_model_id" : "web.providers.duplicate_model_id"));
      event.currentTarget.querySelector("input")?.focus();
      return;
    }
    void onAdd(id).then((ok) => { if (ok) setDraft(""); });
  };
  return <>
    <form className="prov-model-add" onSubmit={submit}>
      <input className={`prov-field-input${error ? " bad" : ""}`} value={draft} onChange={(event) => {
        setDraft(event.target.value);
        setError("");
      }} onKeyDown={(event) => { if (isImeComposing(event) && event.key === "Enter") event.preventDefault(); }}
      aria-invalid={Boolean(error)} aria-label={tr("web.providers.model_id")} spellCheck={false}
      placeholder={tr("web.providers.manual_model")} maxLength={256} />
      <button type="submit" className="button sbtn" disabled={pending}>
        <Icon name="plus" size={13} />{tr("web.models.add")}
      </button>
    </form>
    {error && <p className="settings-problem" role="alert">{error}</p>}
  </>;
}

function ModelsFoot({ provider }: { provider: ProviderStatus }) {
  const tr = useT();
  const listed = provider.listed;
  let text = tr("web.providers.models_never");
  if (listed) {
    const when = relativeTime(tr, new Date(listed.fetched_at * 1000).toISOString());
    text = tr("web.providers.models_count", { count: listed.count, when });
  }
  return <div className="prov-models-foot">
    <span className="hint">{text}</span>
    {listed?.error && <span className="settings-problem">{listed.error}</span>}
  </div>;
}

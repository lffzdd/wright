import { useState, type FormEvent } from "react";
import { useT } from "../../../i18n";
import type { CatalogModelInfo, ProviderStatus } from "../../../types";
import { Icon } from "../../ui/Icon";
import { isImeComposing } from "../../ui/keyboard";
import { relativeTime } from "../memory/labels";
import type { SectionContext } from "./entries";
import { MODEL_KINDS, otherModelsOf, type ModelKind } from "./kindModels";
import { ChatModelRow, OtherModelRow } from "./ProviderModelRows";

export type Availability = { disabled: string[]; locked: boolean; save: (next: string[]) => Promise<void> };

export function modelRef(model: CatalogModelInfo): string {
  return `${model.provider}/${model.name}`;
}

export function isModelOn(model: CatalogModelInfo): boolean {
  return model.enabled !== false;
}

type Shown = "all" | "chat" | ModelKind;

/** The models of one provider: those that chat, then the others by kind. */
export function ProviderModels({ provider, models, ctx, availability, checking, onManualModels }: {
  provider: ProviderStatus; models: CatalogModelInfo[]; ctx: SectionContext;
  availability: Availability; checking: boolean;
  onManualModels: (ids: string[]) => Promise<ProviderStatus | undefined>;
}) {
  const tr = useT();
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<Shown>("all");
  const [lastModel, setLastModel] = useState(false);
  const [manualPending, setManualPending] = useState(false);
  const overview = ctx.runtime.view?.models;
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
  const others = otherModelsOf(overview, provider.id);
  const names = [...models, ...others].map(({ name }) => name);
  const on = models.filter(isModelOn).length;
  const needle = names.length > 5 ? query.trim().toLowerCase() : "";
  const matches = (model: { name: string; ref: string }) => !needle
    || [model.name, model.ref].some((text) => text?.toLowerCase().includes(needle));
  const kinds: Shown[] = MODEL_KINDS.filter((item) => others.some((model) => model.kind === item));
  if (models.length) kinds.unshift("chat");
  // A refresh may take the last model of the kind on screen.
  const view = kinds.includes(kind) ? kind : "all";
  const chat = view === "all" || view === "chat" ? models.filter(matches) : [];
  const rest = others.filter((model) => (view === "all" || view === model.kind) && matches(model));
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

  const local = provider.id === "ollama";
  const hasManual = [...chat, ...rest].some((model) => ids.includes(model.name));
  const removeOf = (name: string) => {
    if (!hasManual) return undefined;
    return ids.includes(name) ? () => { void saveManual(ids.filter((id) => id !== name)); } : null;
  };
  return <div className="prov-models-section">
    {names.length > 0 ? <>
      <div className="prov-models-h">
        <span>{tr("web.providers.models")}</span>
        {models.length > 0 && <span className="prov-models-count">{tr("web.providers.models_on", { on })}</span>}
        {names.length > 5 && <label className="prov-models-search">
          <Icon name="search" size={12} />
          <input type="search" value={query} aria-label={tr("web.settings.model_search")}
            placeholder={tr("web.settings.model_search")} onChange={(event) => setQuery(event.target.value)} />
        </label>}
        {models.length > 0 && (view === "all" || view === "chat") && <span className="prov-models-actions">
          <button type="button" className="text-button" disabled={locked || chat.every(isModelOn)}
            onClick={() => setModels(chat, true)}>{tr("web.providers.enable_all")}</button>
          <button type="button" className="text-button" disabled={locked || !chat.some(isModelOn)}
            onClick={() => setModels(chat, false)}>{tr("web.providers.disable_all")}</button>
        </span>}
      </div>
      {kinds.length > 1 && <div className="filter-chips" role="radiogroup" aria-label={tr("web.models.kinds")}>
        {(["all", ...kinds] as Shown[]).map((value) => <button key={value} type="button" role="radio"
          aria-checked={view === value} onClick={() => setKind(value)}>{tr(`web.models.kind.${value}`)}</button>)}
      </div>}
      {lastModel && <p className="settings-problem" role="alert">{tr("web.providers.last_model")}</p>}
      <ul className="prov-models">
        {chat.length + rest.length === 0 && <li className="prov-models-empty">{tr("web.providers.no_matching_models")}</li>}
        {chat.map((model) => <ChatModelRow key={modelRef(model)} ctx={ctx} model={model}
          enabled={isModelOn(model)} locked={locked} onToggle={(next) => setModels([model], next)}
          remove={removeOf(model.name)} busy={manualPending} />)}
        {rest.map((model) => <OtherModelRow key={model.ref} ctx={ctx} model={model}
          remove={removeOf(model.name)} busy={manualPending} />)}
      </ul>
    </> : <p className="prov-empty">{tr(local ? "web.providers.ollama_empty" : "web.providers.no_models")}</p>}
    {local
      ? <p className="prov-kv-hint prov-models-local">{tr("web.providers.ollama_models_hint")}</p>
      : <ManualModelForm names={names} pending={manualPending} onAdd={(id) => saveManual([...ids, id])} />}
    <ModelsFoot provider={provider} />
  </div>;
}

function ManualModelForm({ names, pending, onAdd }: {
  names: string[]; pending: boolean; onAdd: (id: string) => Promise<boolean>;
}) {
  const tr = useT();
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const id = draft.trim();
    if (!id || /\s/.test(id) || names.some((name) => name.toLowerCase() === id.toLowerCase())) {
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

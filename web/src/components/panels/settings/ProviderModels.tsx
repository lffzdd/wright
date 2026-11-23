import { useState } from "react";
import { Icon } from "../../ui/Icon";
import { useT } from "../../../i18n";
import type { CatalogModelInfo, ProviderStatus } from "../../../types";
import { Switch } from "../capability";
import { relativeTime } from "../memory/labels";
import { formatTokens, formatUsd } from "./fields";

/** Which models are switched off: the same `llm.disabled_models` list the old flat table edited. */
export type Availability = { disabled: string[]; locked: boolean; save: (next: string[]) => void };

export function modelRef(model: CatalogModelInfo): string {
  return `${model.provider}/${model.name}`;
}

export function isModelOn(model: CatalogModelInfo, disabled: string[]): boolean {
  return model.enabled ?? !disabled.includes(modelRef(model));
}

/** The models under one provider, each with a switch, its context window and price, like Loom's model list. */
export function ProviderModels({ provider, models, availability, onRefresh }: {
  provider: ProviderStatus; models: CatalogModelInfo[]; availability: Availability; onRefresh: () => void;
}) {
  const tr = useT();
  const [query, setQuery] = useState("");
  const { disabled, locked, save } = availability;
  const shown = models.filter((model) => model.name.toLowerCase().includes(query.trim().toLowerCase()));
  const own = models.map(modelRef);
  const on = models.filter((model) => isModelOn(model, disabled)).length;
  const setAll = (enabled: boolean) => {
    const rest = disabled.filter((ref) => !own.includes(ref));
    save(enabled ? rest : [...rest, ...own]);
  };
  const toggle = (model: CatalogModelInfo, enabled: boolean) => {
    const ref = modelRef(model);
    save(enabled ? disabled.filter((item) => item !== ref) : [...disabled, ref]);
  };
  // Loom lists models only once the provider is connected; until then a dashed box says what to do.
  if (provider.status !== "ready" || models.length === 0) {
    return <div className="prov-models-section">
      <p className="prov-empty">{tr("web.providers.models_empty")}</p>
      {provider.status === "ready" && <ModelsFoot provider={provider} onRefresh={onRefresh} />}
    </div>;
  }
  return <div className="prov-models-section">
    <div className="prov-models-h">
      <span className="prov-models-title">{tr("web.providers.models")}</span>
      <span className="prov-models-count">{tr("web.providers.models_enabled", { on, total: models.length })}</span>
      {models.length > 5 && <label className="prov-models-search">
        <Icon name="search" size={12} />
        <input type="search" value={query} aria-label={tr("web.settings.model_search")}
          placeholder={tr("web.settings.model_search")} onChange={(event) => setQuery(event.target.value)} />
      </label>}
      <span className="prov-models-actions">
        <button type="button" className="text-button" disabled={locked || models.length === 0}
          onClick={() => setAll(true)}>{tr("web.providers.enable_all")}</button>
        <button type="button" className="text-button" disabled={locked || models.length === 0}
          onClick={() => setAll(false)}>{tr("web.providers.disable_all")}</button>
      </span>
    </div>
    <ul className="prov-models">
      {shown.map((model) => {
        const enabled = isModelOn(model, disabled);
        return <li key={modelRef(model)} className={`prov-model${enabled ? "" : " off"}`}>
          <Switch compact label={tr("web.providers.toggle_model", { name: model.name })} checked={enabled}
            disabled={locked} onChange={(next) => toggle(model, next)} />
          <span className="prov-model-name">{model.name}</span>
          <span className="prov-model-ctx">{model.context_window ? formatTokens(model.context_window) : ""}</span>
          <span className="prov-model-price">
            {model.price ? `${formatUsd(model.price.input)} / ${formatUsd(model.price.output)}` : ""}
          </span>
        </li>;
      })}
    </ul>
    <ModelsFoot provider={provider} onRefresh={onRefresh} />
  </div>;
}

/** When the model list was last fetched, and the refresh that asks again. */
function ModelsFoot({ provider, onRefresh }: { provider: ProviderStatus; onRefresh: () => void }) {
  const tr = useT();
  const listed = provider.listed;
  const error = provider.status === "key_refused" ? null : listed?.error;
  let text = tr("web.providers.models_never");
  if (listed) {
    const when = relativeTime(tr, new Date(listed.fetched_at * 1000).toISOString());
    text = tr("web.providers.models_count", { count: listed.count, when });
  }
  return <div className="prov-models-foot">
    <span className="hint">{text}</span>
    {error && <span className="settings-problem">{error}</span>}
    {provider.status === "ready" && <button type="button" className="text-button" onClick={onRefresh}>
      {tr("web.providers.refresh")}
    </button>}
  </div>;
}

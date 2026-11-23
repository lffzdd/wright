import { Icon } from "../../ui/Icon";
import { useState } from "react";
import { useT } from "../../../i18n";
import type { SectionContext } from "./entries";
import { ProviderAddForm } from "./ProviderAddForm";
import { ProviderRow } from "./ProviderRow";
import type { Availability } from "./ProviderModels";
import { useProviderActions } from "./providers";

/** Every provider in one list, each a summary row that opens to its details; then a form to add one. */
export function ProvidersCard({ ctx }: { ctx: SectionContext }) {
  const tr = useT();
  const actions = useProviderActions(ctx);
  const [adding, setAdding] = useState(false);
  const overview = ctx.runtime.view?.models;
  const switched = ctx.runtime.item("llm.disabled_models");
  if (!overview) return null;
  const availability: Availability = {
    disabled: Array.isArray(switched?.value) ? switched.value.map(String) : [],
    locked: Boolean(switched?.env_override),
    save: (next) => { void ctx.runtime.save("llm.disabled_models", next, "user"); },
  };
  return <div className="providers-card">
    {overview.config.error && <p className="settings-problem settings-gated" role="alert">
      {tr("web.providers.config_error", { error: overview.config.error })}
    </p>}
    {overview.providers.length > 0 && <ul className="provider-list">
      {overview.providers.map((provider) => <ProviderRow key={provider.id} provider={provider}
        models={overview.models} ctx={ctx} actions={actions} availability={availability} />)}
    </ul>}
    {adding
      ? <ProviderAddForm templates={overview.templates} onCancel={() => setAdding(false)}
        onAdd={async (form) => {
          const added = await actions.add(form);
          if (added) setAdding(false);
        }} />
      : <div className="settings-card-foot">
        <button type="button" className="text-button entry-add" onClick={() => setAdding(true)}>
          <Icon name="plus" size={12} />{tr("web.providers.add")}
        </button>
        <span className="hint">{tr("web.providers.foot_hint")}</span>
      </div>}
  </div>;
}

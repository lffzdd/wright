import { Icon } from "../../ui/Icon";
import { useRef, useState } from "react";
import { useT } from "../../../i18n";
import type { SectionContext } from "./entries";
import { ProviderAddForm } from "./ProviderAddForm";
import { ProviderRow } from "./ProviderRow";
import { isModelOn, type Availability } from "./ProviderModels";
import { useProviderActions } from "./providers";

/** The provider summary, add form, and connection cards. */
export function ProvidersCard({ ctx }: { ctx: SectionContext }) {
  const tr = useT();
  const actions = useProviderActions(ctx);
  const [adding, setAdding] = useState(false);
  const [opened, setOpened] = useState<string>();
  const [saving, setSaving] = useState(false);
  const addButton = useRef<HTMLButtonElement>(null);
  const saveLock = useRef(false);
  const overview = ctx.runtime.view?.models;
  const switched = ctx.runtime.item("llm.disabled_models");
  if (!overview) return null;
  const ready = new Set(overview.providers.filter((provider) => provider.status === "ready").map(({ id }) => id));
  const available = overview.models.filter((model) => ready.has(model.provider) && isModelOn(model)).length;
  const availability: Availability = {
    disabled: Array.isArray(switched?.value) ? switched.value.map(String) : [],
    locked: saving || Boolean(switched?.env_override),
    save: async (next) => {
      if (saveLock.current) return;
      saveLock.current = true;
      setSaving(true);
      try {
        await ctx.runtime.save("llm.disabled_models", next, "user");
      } finally {
        saveLock.current = false;
        setSaving(false);
      }
    },
  };
  return <div className="providers-card" id="settings-providers">
    {overview.config.error && <p className="settings-problem settings-gated" role="alert">
      {tr("web.providers.config_error", { error: overview.config.error })}
    </p>}
    <div className="prov-summary">
      <span>{tr("web.providers.summary", { connected: ready.size, total: overview.providers.length, available })}</span>
      <button ref={addButton} type="button" className="button sbtn" aria-expanded={adding}
        disabled={adding} onClick={() => setAdding(true)}>
        <Icon name="plus" size={14} />{tr("web.providers.add")}
      </button>
    </div>
    {adding && <ProviderAddForm templates={overview.templates} onCancel={() => {
      setAdding(false);
      requestAnimationFrame(() => addButton.current?.focus());
    }} onAdd={async (form, key) => {
      const added = await actions.add(form);
      if (!added) return;
      setOpened(added.id);
      if (key && added.key_env && await ctx.secrets.set(added.key_env, key)) {
        await actions.refresh(added.id);
      } else {
        ctx.secrets.reload();
        await ctx.runtime.reload();
      }
      setAdding(false);
    }} />}
    {overview.providers.length > 0 && <ul className="provider-list">
      {overview.providers.map((provider) => <ProviderRow key={provider.id} provider={provider}
        models={overview.models.filter((model) => model.provider === provider.id)} ctx={ctx} actions={actions}
        availability={availability} initiallyOpen={opened === provider.id} />)}
    </ul>}
  </div>;
}

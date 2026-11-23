import { Icon } from "../../ui/Icon";
import { useState, type CSSProperties } from "react";
import { useT } from "../../../i18n";
import type { CatalogModelInfo, ProviderStatus } from "../../../types";
import { Tag } from "../capability";
import type { SectionContext } from "./entries";
import { ProviderDetails } from "./ProviderDetails";
import { isModelOn, type Availability } from "./ProviderModels";
import { providerBrand } from "./providerBrand";
import type { ProviderActions } from "./providers";

const STATE_TONE = {
  ready: "ok", key_refused: "danger", needs_key: "neutral", needs_base_url: "warning", disabled: "neutral",
} as const;

/** Rows open on their own when something needs the user: a refused key or an endpoint still missing. */
function needsAttention(provider: ProviderStatus): boolean {
  return provider.status === "key_refused" || (provider.needs_base_url && !provider.base_url);
}

/** One provider: a summary row that opens to its details, like Loom's provider list. */
export function ProviderRow({ provider, models, ctx, actions, availability }: {
  provider: ProviderStatus; models: CatalogModelInfo[]; ctx: SectionContext; actions: ProviderActions;
  availability: Availability;
}) {
  const [open, setOpen] = useState(() => provider.enabled && needsAttention(provider));
  const refresh = () => { actions.refresh(provider.id).catch(() => undefined); };
  const classes = [
    "prov-row",
    open ? "open" : "",
    provider.status === "needs_key" ? "idle" : "",
    provider.enabled ? "" : "off",
  ].filter(Boolean).join(" ");
  return <li className={classes}>
    <Summary provider={provider} models={models} availability={availability} open={open}
      onToggle={() => setOpen((value) => !value)} />
    {open && <ProviderDetails provider={provider} models={models} ctx={ctx} actions={actions}
      availability={availability} onRefresh={refresh} />}
  </li>;
}

/** Mark, name, status with the enabled-model count, and the first models as chips; the chevron opens it. */
function Summary({ provider, models, availability, open, onToggle }: {
  provider: ProviderStatus; models: CatalogModelInfo[]; availability: Availability; open: boolean; onToggle: () => void;
}) {
  const tr = useT();
  const { mark, color } = providerBrand(provider.id, provider.name);
  const own = models.filter((model) => model.provider === provider.id);
  const enabled = own.filter((model) => isModelOn(model, availability.disabled));
  // Loom shows chips only for a connected provider: an unconfigured one has nothing in use yet.
  const names = provider.status === "ready" ? enabled.map((model) => model.name) : [];
  const tone = STATE_TONE[provider.status];
  const label = tr(`web.providers.status.${provider.status}`);
  const count = provider.status === "ready"
    ? tr("web.providers.models_enabled", { on: enabled.length, total: own.length }) : "";
  return <button type="button" className="prov-head" aria-expanded={open} onClick={onToggle}>
    <span aria-hidden="true" className="pmark lg" style={{ "--pc": color } as CSSProperties}>{mark}</span>
    <span className="prov-main">
      <span className="prov-name">{provider.name}{!provider.builtin && <Tag>{tr(`web.providers.protocol.${provider.protocol}`)}</Tag>}</span>
      <span className="prov-status"><span className={`prov-dot ${tone}`} aria-hidden="true" />
        <span>{label}</span>{count && <span>· {count}</span>}</span>
    </span>
    {names.length > 0 && <span className="prov-chips">
      {names.slice(0, 2).map((name) => <span key={name}>{name}</span>)}
      {names.length > 2 && <span>+{names.length - 2}</span>}
    </span>}
    <Icon name="chevron" size={15} className="prov-caret" />
  </button>;
}

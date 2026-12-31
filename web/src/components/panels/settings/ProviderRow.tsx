import { Icon } from "../../ui/Icon";
import { useEffect, useId, useRef, useState, type CSSProperties } from "react";
import { useT } from "../../../i18n";
import type { CatalogModelInfo, ProviderStatus } from "../../../types";
import { confirmDialog } from "../../ui/dialogs";
import { Switch } from "../capability";
import type { SectionContext } from "./entries";
import { KIND_ROLES } from "./kindModels";
import { CHAT_ROLES, resolveCatalogModel } from "./modelCatalog";
import { ProviderDetails } from "./ProviderDetails";
import { isModelOn, type Availability } from "./ProviderModels";
import { providerBrand } from "./providerBrand";
import type { ProviderActions } from "./providers";
import { display } from "./useRuntimeSettings";
import { Tag } from "../../ui/Tag";

const STATE_TONE = {
  ready: "ok", key_refused: "danger", needs_key: "neutral", needs_base_url: "warning", disabled: "neutral",
} as const;

/** One provider: a summary row that opens to its details, like Loom's provider list. */
export function ProviderRow({ provider, models, ctx, actions, availability, initiallyOpen }: {
  provider: ProviderStatus; models: CatalogModelInfo[]; ctx: SectionContext; actions: ProviderActions;
  availability: Availability; initiallyOpen: boolean;
}) {
  const tr = useT();
  const [open, setOpen] = useState(() => initiallyOpen || (provider.enabled && provider.status === "key_refused"));
  const [checking, setChecking] = useState(false);
  const [changingEnabled, setChangingEnabled] = useState(false);
  const row = useRef<HTMLLIElement>(null);
  const busy = useRef(false);
  const detailId = useId();
  const refresh = async () => {
    if (busy.current) return;
    busy.current = true;
    setChecking(true);
    try {
      await actions.refresh(provider.id);
    } finally {
      busy.current = false;
      setChecking(false);
    }
  };
  const changeEnabled = async (enabled: boolean) => {
    if (busy.current) return;
    busy.current = true;
    try {
      if (!enabled) {
        const roles = assignedRoles(ctx, provider.id);
        if (roles.length && !await confirmDialog({
          title: tr("web.providers.disable_confirm", { name: provider.name }),
          message: tr("web.providers.disable_assigned", { roles: roles.join(" · ") }),
          confirmLabel: tr("web.providers.turn_off"),
          danger: true,
        })) return;
      }
      setChangingEnabled(true);
      await actions.update(provider.id, { enabled });
    } finally {
      busy.current = false;
      setChangingEnabled(false);
    }
  };
  useEffect(() => {
    if (!open || !initiallyOpen) return;
    row.current?.scrollIntoView?.({ block: "nearest" });
  }, [initiallyOpen, open]);
  const toggle = () => {
    setOpen(!open);
    if (open) return;
    const calm = document.documentElement.hasAttribute("data-calm") ||
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    requestAnimationFrame(() => row.current?.scrollIntoView?.({ block: "nearest", behavior: calm ? "instant" : "smooth" }));
  };
  const classes = [
    "prov-row",
    open ? "open" : "",
    provider.status === "needs_key" ? "idle" : "",
    provider.enabled ? "" : "off",
  ].filter(Boolean).join(" ");
  return <li ref={row} className={classes}>
    <div className="prov-header">
      <Summary provider={provider} models={models} open={open} checking={checking}
        detailId={detailId} onToggle={toggle} />
      <Switch compact label={tr("web.providers.enable_provider", { name: provider.name })}
        title={tr("web.providers.enable_provider", { name: provider.name })}
        checked={provider.enabled} disabled={checking || changingEnabled}
        onChange={(enabled) => { void changeEnabled(enabled); }} />
    </div>
    {open && <div id={detailId} aria-busy={checking}>
      <ProviderDetails provider={provider} models={models} ctx={ctx} actions={actions}
        availability={availability} checking={checking} onRefresh={() => { void refresh(); }} />
    </div>}
  </li>;
}

function assignedRoles(ctx: SectionContext, providerId: string): string[] {
  const view = ctx.runtime.view;
  const roles = new Set([...CHAT_ROLES, ...Object.values(KIND_ROLES).flat()]);
  return (view?.settings ?? []).flatMap((setting) => {
    if (!roles.has(setting.key)) return [];
    const value = display(setting.value);
    const model = resolveCatalogModel(view?.models, value);
    if (model ? model.provider === providerId : value.startsWith(`${providerId}/`)) {
      return [ctx.tr(`web.setting.${setting.key}`)];
    }
    return [];
  });
}

/** Mark, name, status with the enabled-model count, and the first models as chips; the chevron opens it. */
function Summary({ provider, models, open, checking, detailId, onToggle }: {
  provider: ProviderStatus; models: CatalogModelInfo[]; open: boolean; checking: boolean;
  detailId: string; onToggle: () => void;
}) {
  const tr = useT();
  const { mark, color } = providerBrand(provider.id, provider.name);
  const enabled = models.filter(isModelOn);
  // Loom shows chips only for a connected provider: an unconfigured one has nothing in use yet.
  const names = provider.status === "ready" && !checking && !open ? enabled : [];
  const tone = checking ? "busy" : STATE_TONE[provider.status];
  const state = provider.status === "needs_key" && provider.sign_in ? "needs_key_or_sign_in" : provider.status;
  const label = tr(checking ? "web.providers.checking" : `web.providers.status.${state}`);
  const count = provider.status === "ready" && !checking
    ? tr("web.providers.models_enabled", { on: enabled.length, total: models.length }) : "";
  return <button type="button" className="prov-head" aria-expanded={open}
    aria-controls={open ? detailId : undefined} onClick={onToggle}>
    <span aria-hidden="true" className="pmark lg" style={{ "--pc": color } as CSSProperties}>{mark}</span>
    <span className="prov-main">
      <span className="prov-name"><span>{provider.name}</span>{provider.id === "ollama" && <Tag>{tr("web.providers.local")}</Tag>}
        {provider.id === "openrouter" && <Tag>{tr("web.providers.router")}</Tag>}
        {!provider.builtin && provider.id !== "ollama" && provider.id !== "openrouter" &&
          <Tag>{tr(`web.providers.protocol.${provider.protocol}`)}</Tag>}</span>
      <span className={`prov-status ${tone}`} aria-live="polite">
        <span className={`prov-dot ${tone}`} aria-hidden="true" />
        <span><span>{label}</span>{count && ` · ${count}`}</span>
      </span>
    </span>
    {names.length > 0 && <span className="prov-chips">
      {names.slice(0, 2).map((model) => <span key={model.ref}>{model.name}</span>)}
      {names.length > 2 && <span>+{names.length - 2}</span>}
    </span>}
    <Icon name="chevron" size={15} className="prov-caret" />
  </button>;
}

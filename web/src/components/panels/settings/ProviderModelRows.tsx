import type { ReactNode } from "react";
import { formatTokens } from "../../../numbers";
import { useT } from "../../../i18n";
import type { CatalogModelInfo, ModelCapability } from "../../../types";
import { Icon, type IconName } from "../../ui/Icon";
import { Switch, Tag } from "../capability";
import type { SectionContext } from "./entries";
import { formatUsd } from "./fields";
import { KIND_ROLES, type OtherModel } from "./kindModels";
import { CHAT_ROLES, sameModel } from "./modelCatalog";
import { UseFor } from "./UseFor";
import { display } from "./useRuntimeSettings";

const CAP_ICON: Record<ModelCapability, IconName> = {
  vision: "eye",
  tools: "terminal",
  reasoning: "sparkle",
};

/** Takes back a model that was added by hand; `null` keeps the column where another row has the button. */
export type Remove = (() => void) | null | undefined;

/** What the model is used for now, as tags after its name. */
function Uses({ ctx, value, roles }: { ctx: SectionContext; value: string; roles: readonly string[] }) {
  const tr = useT();
  return roles
    .filter((key) => sameModel(ctx.runtime.view?.models, display(ctx.runtime.item(key)?.value), value))
    .map((key) => <Tag key={key} tone="accent">{tr(`web.setting.${key}`)}</Tag>);
}

function RowEnd({ name, remove, busy, children }: {
  name: string; remove: Remove; busy: boolean; children: ReactNode;
}) {
  const tr = useT();
  return <>
    {children}
    {remove && <button type="button" className="icon-button prov-model-remove" disabled={busy}
      aria-label={tr("web.models.remove", { name })} onClick={remove}><Icon name="x" size={12} /></button>}
    {remove === null && <span aria-hidden="true" />}
  </>;
}

/** A model that chats: whether it is offered, what it can do and what it costs. */
export function ChatModelRow({ ctx, model, enabled, locked, onToggle, remove, busy }: {
  ctx: SectionContext; model: CatalogModelInfo; enabled: boolean; locked: boolean;
  onToggle: (enabled: boolean) => void; remove: Remove; busy: boolean;
}) {
  const tr = useT();
  const ref = `${model.provider}/${model.name}`;
  return <li className={`prov-model${enabled ? "" : " off"}${remove === undefined ? " no-remove" : ""}`}>
    <Switch compact label={tr("web.providers.toggle_model", { name: model.name })} checked={enabled}
      disabled={locked} onChange={onToggle} />
    <div className="prov-model-main">
      <div className="prov-model-name" title={model.name}>
        <span>{model.name}</span>
        {model.preset && <Tag>{tr("web.providers.preset")}</Tag>}
        <Uses ctx={ctx} value={model.ref} roles={CHAT_ROLES} />
      </div>
      <div className="prov-model-id" title={ref}>{ref}</div>
    </div>
    <span className="mr-caps">
      {(model.capabilities ?? []).map((cap) => {
        const label = tr(`web.providers.cap.${cap}`);
        return <span key={cap} className="cap" data-tip={label} aria-label={label}><Icon name={CAP_ICON[cap]} size={12} /></span>;
      })}
    </span>
    <span className="prov-model-ctx" title={tr("web.context.window")}>
      {model.context_window ? formatTokens(model.context_window) : "—"}
    </span>
    <span className="prov-model-price" title={tr("web.providers.price_units")}>
      {model.price ? `${formatUsd(model.price.input)} / ${formatUsd(model.price.output)}` : "—"}
    </span>
    <RowEnd name={model.name} remove={remove} busy={busy}>
      <UseFor ctx={ctx} name={model.name} value={model.ref} roles={CHAT_ROLES} required={["llm.model"]} disabled={!enabled} />
    </RowEnd>
  </li>;
}

/** An image, speech, vector or rerank model. It is used where it is chosen, so there is nothing to switch off. */
export function OtherModelRow({ ctx, model, remove, busy }: {
  ctx: SectionContext; model: OtherModel; remove: Remove; busy: boolean;
}) {
  const tr = useT();
  const roles = KIND_ROLES[model.kind];
  return <li className={`prov-model other${remove === undefined ? " no-remove" : ""}`}>
    <div className="prov-model-main">
      <div className="prov-model-name" title={model.name}>
        <span>{model.name}</span>
        <Uses ctx={ctx} value={model.ref} roles={roles} />
      </div>
      <div className="prov-model-id" title={model.ref}>{model.ref}</div>
    </div>
    <Tag>{tr(`web.models.kind.${model.kind}`)}</Tag>
    <RowEnd name={model.name} remove={remove} busy={busy}>
      <UseFor ctx={ctx} name={model.name} value={model.ref} roles={roles} />
    </RowEnd>
  </li>;
}

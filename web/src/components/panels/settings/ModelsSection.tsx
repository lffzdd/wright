import { Icon } from "../../ui/Icon";
import { useState } from "react";
import { Switch } from "../capability";
import { useT } from "../../../i18n";
import type { ModelOverview, RuntimeSetting } from "../../../types";
import { RangeControl } from "./AppearanceControls";
import { contextFormat, EntryTable, priceFormat } from "./EntryTable";
import { present, type Entry, type SectionContext } from "./entries";
import type { ControlProps } from "./fields";
import { ModelPicker } from "./ModelPicker";
import { ProvidersCard } from "./ProvidersCard";
import { display } from "./useRuntimeSettings";

export function modelsEntries(ctx: SectionContext): Entry[] {
  const { tr, runtime } = ctx;
  const overview = runtime.view?.models;
  const problems = overview?.problems ?? {};
  const modelItem = runtime.item("llm.model");
  const memoryItem = runtime.item("llm.memory_model");
  const modelsItem = runtime.item("llm.models");
  const providerTerms = [
    tr("web.settings.group.connection"), tr("web.providers.add"),
    ...(overview?.providers ?? []).flatMap((provider) => [provider.name, provider.key_env, provider.base_url ?? ""]),
    ...(overview?.templates ?? []).map((item) => item.name),
    tr("web.models.chatgpt"), tr("web.models.chatgpt_continue"), "providers.json",
  ].join(" ");
  return present([
    modelItem && ctx.row("llm.model", {
      control: modelControl(modelItem, overview, tr("web.runtime.empty")), problem: problems["llm.model"],
    }, "models"),
    memoryItem && ctx.row("llm.memory_model", {
      control: modelControl(memoryItem, overview, tr("web.models.same_as_main")), problem: problems["llm.memory_model"],
    }, "models"),
    modelsItem && ctx.row("llm.models", { stacked: true, control: modelListControl(modelsItem, overview) }, "models"),
    ...["llm.fast_model", "llm.plan_model", "llm.fallback_model"].map((key) => {
      const item = runtime.item(key);
      return item && ctx.row(key, { control: modelControl(item, overview, tr("web.runtime.empty")), problem: problems[key] },
        "models");
    }),
    { id: "connection", group: "connection", terms: providerTerms, node: <ProvidersCard ctx={ctx} /> },
    ctx.row("llm.disabled_models", {
      stacked: true, control: ({ apply, disabled, stored }) =>
        <ModelAvailability models={overview?.models ?? []} apply={apply} disabled={disabled} stored={stored} />,
    }, "models"),
    ctx.row("llm.reasoning_effort", {}, "reasoning"),
    ctx.row("llm.output_limit", {}, "reasoning"),
    ctx.row("llm.auto_compact", {}, "compact"),
    runtime.item("llm.auto_compact")?.value !== false && ctx.row("llm.compact_threshold", { control: (props) =>
      <RangeControl {...props} min={50} max={95} step={5} unit="%"
        fallback={Number(runtime.item("llm.compact_threshold")?.value ?? 75)} /> }, "compact"),
  ]);
}

function ModelAvailability({ models, apply, stored, disabled }: {
  models: NonNullable<ModelOverview["models"]>; apply: ControlProps["apply"]; stored: unknown; disabled: boolean;
}) {
  const tr = useT();
  const [query, search] = useState("");
  const off = Array.isArray(stored) ? stored.map(String) : [];
  const matching = models.filter((item) => `${item.provider}/${item.name}`.toLowerCase().includes(query.toLowerCase()));
  return <div className="mlist">
    <input type="search" aria-label={tr("web.settings.model_search")} placeholder={tr("web.settings.model_search")}
      value={query} onChange={(event) => search(event.target.value)} />
    <ul className="model-availability">
      {matching.map((item) => {
        const ref = `${item.provider}/${item.name}`;
        const checked = item.enabled ?? !off.includes(ref);
        return <li key={ref} className="mrow">
          <Switch compact label={ref} checked={checked} disabled={disabled}
            onChange={(enabled) => apply(enabled ? off.filter((name) => name !== ref) : [...off, ref])} />
          <code>{ref}</code>
        </li>;
      })}
    </ul>
  </div>;
}

export function contextEntries(ctx: SectionContext): Entry[] {
  const { tr } = ctx;
  const suggestions = ctx.runtime.view?.models?.models.map((model) => model.ref) ?? [];
  const listOf = (stored: unknown) => Array.isArray(stored) ? stored.map(String) : [];
  return present([
    ctx.row("llm.context_limit"),
    ctx.row("llm.context_limits", {
      stacked: true,
      control: ({ label, stored, disabled, apply }) => <EntryTable label={label} format={contextFormat(tr)}
        stored={listOf(stored)} disabled={disabled} suggestions={suggestions} addLabel={tr("web.entries.add_limit")} apply={apply} />,
    }),
    ctx.row("llm.prices", {
      stacked: true,
      control: ({ label, stored, disabled, apply }) => <EntryTable label={label} format={priceFormat(tr)}
        stored={listOf(stored)} disabled={disabled} suggestions={suggestions} addLabel={tr("web.entries.add_price")} apply={apply} />,
    }),
    ctx.row("llm.model_list_refresh_hours"),
  ]);
}

/** Model name fields: catalog suggestions plus any typed name. */
export function modelControl(item: RuntimeSetting, overview: ModelOverview | undefined, emptyLabel: string) {
  return ({ label, stored, disabled, apply }: ControlProps) => <ModelPicker label={label} overview={overview}
    disabled={disabled} value={typeof stored === "string" ? stored : ""}
    placeholder={display(item.value) || emptyLabel}
    onCommit={apply} />;
}

/** `llm.models`: chips, plus a picker that adds one. */
export function modelListControl(item: RuntimeSetting, overview: ModelOverview | undefined) {
  return (props: ControlProps) => <ModelListField item={item} overview={overview} {...props} />;
}

function ModelListField({ item, overview, label, stored, disabled, apply }: ControlProps & {
  item: RuntimeSetting;
  overview: ModelOverview | undefined;
}) {
  const tr = useT();
  const own = Array.isArray(stored) ? stored.map(String) : [];
  const effective = Array.isArray(item.value) ? item.value.map(String) : [];
  const ready = new Set(overview?.providers.filter((provider) => provider.status === "ready").map((provider) => provider.id));
  const presets = (overview?.models ?? [])
    .filter((model) => model.preset && ready.has(model.provider))
    .map((model) => model.ref);
  const save = (next: string[]) => apply(next.length ? next : null);
  const empty = presets.length ? tr("web.models.presets_used", { names: presets.join(", ") }) : tr("web.models.no_presets");
  return <div className="model-list">
    {own.length > 0
      ? <ul className="chip-list" aria-label={label}>
        {own.map((name) => <li key={name} className="chip">
          <span>{name}</span>
          {!disabled && <button type="button" aria-label={tr("web.models.remove", { name })}
            onClick={() => save(own.filter((entry) => entry !== name))}><Icon name="x" size={10} /></button>}
        </li>)}
      </ul>
      : <p className="hint model-list-empty">{effective.length ? tr("web.runtime.in_use", { value: effective.join(", ") }) : empty}</p>}
    {!disabled && <ModelPicker label={tr("web.models.add")} overview={overview} value="" clearOnCommit exclude={own}
      placeholder={tr("web.models.add_placeholder")}
      onCommit={(name) => { if (name && !own.includes(name)) save([...own, name]); }} />}
  </div>;
}

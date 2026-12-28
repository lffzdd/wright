import { useT } from "../../../i18n";
import type { ModelOverview, RuntimeSetting } from "../../../types";
import { promptDialog } from "../../ui/dialogs";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { Select } from "../../ui/Select";
import { RangeControl } from "./AppearanceControls";
import { contextFormat, EntryTable, priceFormat } from "./EntryTable";
import { MODELS_TABS, present, settingTerms, type Entry, type SectionContext } from "./entries";
import { choiceLabel, TextSetting, type ControlProps } from "./fields";
import { keyStorageEntries } from "./KeyStorage";
import { imageEntries, kindModelEntry } from "./kindModels";
import { ModelRolePicker } from "./ModelRolePicker";
import { MODEL_ROLES, resolveCatalogModel } from "./modelCatalog";
import { ModelChoices } from "./ModelChoices";
import { ProvidersCard } from "./ProvidersCard";
import { display } from "./useRuntimeSettings";

export function modelsEntries(ctx: SectionContext): Entry[] {
  const parts = { roles: assignmentEntries, providers: providerEntries, options: optionEntries };
  if (ctx.searching) return MODELS_TABS.flatMap((tab) => parts[tab](ctx));
  return parts[ctx.modelsTab](ctx);
}

/** Every use of a model, with the same picker. */
function assignmentEntries(ctx: SectionContext): Entry[] {
  const { tr, runtime } = ctx;
  const overview = runtime.view?.models;
  const main = resolveCatalogModel(overview, display(runtime.item("llm.model")?.value));
  const modelsItem = runtime.item("llm.models");
  const [primaryKey, ...secondaryKeys] = MODEL_ROLES;
  const off = (section: "knowledge" | "memory") =>
    runtime.item(`${section}.enabled`)?.value === false ? tr(`web.models.${section}_off`) : undefined;
  return present([
    roleEntry(ctx, primaryKey, overview, main, "models"),
    modelsItem && {
      id: modelsItem.key, group: "models", terms: settingTerms(tr, modelsItem),
      node: <ModelChoices key={ctx.projectId ?? ""} item={modelsItem} ctx={ctx} />,
    },
    ...secondaryKeys.map((key) => roleEntry(ctx, key, overview, main, "model_roles")),
    ...imageEntries(ctx, "media"),
    kindModelEntry(ctx, "voice.model", "media"),
    // A search finds these in the sections they belong to.
    ...(ctx.searching ? [] : [
      kindModelEntry(ctx, "knowledge.embedding_model", "retrieval", off("knowledge")),
      kindModelEntry(ctx, "knowledge.rerank_model", "retrieval", off("knowledge")),
      kindModelEntry(ctx, "memory.embedding_model", "retrieval", off("memory")),
    ]),
  ]);
}

function providerEntries(ctx: SectionContext): Entry[] {
  const { tr } = ctx;
  const overview = ctx.runtime.view?.models;
  const terms = [
    tr("web.settings.group.connection"), tr("web.providers.add"),
    ...(overview?.providers ?? []).flatMap((provider) => [provider.name, provider.key_env, provider.base_url ?? ""]),
    ...(overview?.templates ?? []).map((item) => item.name),
    tr("web.models.chatgpt"), tr("web.models.chatgpt_continue"), "providers.json",
  ].join(" ");
  return [{ id: "connection", group: "connection", terms, node: <ProvidersCard ctx={ctx} /> }, ...keyStorageEntries(ctx)];
}

function optionEntries(ctx: SectionContext): Entry[] {
  const { tr, runtime } = ctx;
  const main = resolveCatalogModel(runtime.view?.models, display(runtime.item("llm.model")?.value));
  const effort = runtime.item("llm.reasoning_effort");
  const output = runtime.item("llm.output_limit");
  const idle = runtime.item("llm.idle_timeout");
  return present([
    effort && ctx.row(effort.key, {
      showMenu: false, control: (props) => <ReasoningEffort item={effort} levels={main?.efforts} {...props} />,
    }, "reasoning"),
    output && ctx.row(output.key, {
      showMenu: false, control: (props) => <OutputLimit item={output} {...props} />,
    }, "reasoning"),
    idle && ctx.row(idle.key, {
      control: (props) => <TextSetting item={idle} {...props} suffix={tr("web.unit.seconds")} />,
    }, "reasoning"),
  ]);
}

export function contextEntries(ctx: SectionContext): Entry[] {
  const { tr, runtime } = ctx;
  const overview = runtime.view?.models;
  const main = resolveCatalogModel(overview, display(runtime.item("llm.model")?.value));
  const autoCompact = runtime.item("llm.auto_compact")?.value !== false;
  const suggestions = runtime.view?.models?.models.map((model) => model.ref) ?? [];
  const listOf = (stored: unknown) => Array.isArray(stored) ? stored.map(String) : [];
  const contextLimit = runtime.item("llm.context_limit");
  return present([
    ctx.row("llm.auto_compact", {}, "compact"),
    autoCompact && ctx.row("llm.compact_strategy", {}, "compact"),
    autoCompact && ctx.row("llm.compact_threshold", { control: (props) =>
      <RangeControl {...props} min={50} max={95} step={5} unit="%"
        fallback={Number(runtime.item("llm.compact_threshold")?.value ?? 75)} /> }, "compact"),
    roleEntry(ctx, "llm.compact_model", overview, main, "compact"),
    contextLimit && ctx.row("llm.context_limit", {
      control: (props) => <TextSetting item={contextLimit} {...props}
        suffix={tr("web.unit.tokens")}
        placeholder={Number(contextLimit.value ?? 0) === 0 ? tr("web.settings.model_default") : undefined} />,
    }, "overrides"),
    ctx.row("llm.context_limits", {
      stacked: true,
      control: ({ label, stored, disabled, apply }) => <EntryTable label={label} format={contextFormat(tr)}
        stored={listOf(stored)} disabled={disabled} suggestions={suggestions} addLabel={tr("web.entries.add_limit")} apply={apply} />,
    }, "overrides"),
    ctx.row("llm.prices", {
      stacked: true,
      control: ({ label, stored, disabled, apply }) => <EntryTable label={label} format={priceFormat(tr)}
        stored={listOf(stored)} disabled={disabled} suggestions={suggestions} addLabel={tr("web.entries.add_price")} apply={apply} />,
    }, "overrides"),
  ]);
}

/** The row that picks the model of one role, for the sections that use it. */
export function modelRoleEntry(ctx: SectionContext, key: string, group: string): Entry | null {
  const overview = ctx.runtime.view?.models;
  const main = resolveCatalogModel(overview, display(ctx.runtime.item("llm.model")?.value));
  return roleEntry(ctx, key, overview, main, group, false);
}

function roleEntry(ctx: SectionContext, key: string, overview: ModelOverview | undefined,
  main: ReturnType<typeof resolveCatalogModel>, group = "models", showHint = true): Entry | null {
  const item = ctx.runtime.item(key);
  if (!item) return null;
  const { tr } = ctx;
  const current = resolveCatalogModel(overview, display(item.value));
  const followsMain = !["llm.model", "llm.fallback_model", "llm.review_model"].includes(key);
  let advice: string | undefined;
  if (key === "llm.fallback_model" && main && current?.provider === main.provider) {
    advice = tr("web.models.same_provider", { provider: main.providerName });
  }
  if (key === "llm.fast_model" && main?.price && current?.price && current.price.input > main.price.input) {
    advice = tr("web.models.fast_cost");
  }
  const fastDefault = key === "llm.fast_model" ? display(ctx.runtime.item("llm.memory_model")?.value) : "";
  let empty = "";
  if (followsMain) empty = tr(fastDefault ? "web.models.same_as_memory" : "web.models.same_as_main");
  if (key === "llm.fallback_model") empty = tr("web.models.no_fallback");
  if (key === "llm.review_model") empty = tr("web.models.small_of_provider");
  return ctx.row(key, {
    advice, problem: overview?.problems?.[key], showHint, showMenu: false, resetInControl: Boolean(empty),
    control: ({ label, stored, disabled, apply, actions }: ControlProps) => <ModelRolePicker
      label={label} value={display(stored ?? item.value)}
      empty={empty} off={key === "llm.fallback_model"} detail={followsMain ? fastDefault || main?.name : undefined}
      overview={overview} disabled={disabled} apply={apply} actions={actions}
      onManage={() => ctx.openSection("models", "providers")} />,
  }, group);
}

/** The levels of the main model, or the ones most models share when it has none of its own. */
function ReasoningEffort({ item, levels, label, disabled, apply }: ControlProps & {
  item: RuntimeSetting; levels?: string[];
}) {
  const tr = useT();
  const offered = new Set(["default", ...(levels?.length ? levels : ["low", "medium", "high"]), display(item.value)]);
  return <SegmentedControl className="reasoning-segments" ariaLabel={label} disabled={disabled}
    value={display(item.value)}
    options={item.choices.filter((value) => offered.has(value)).map((value) => {
      const title = choiceLabel(tr, item.key, value);
      return { value, title, ariaLabel: title, label: value === "default" ? tr("web.models.effort_default") : title };
    })}
    onChange={(value) => apply(value === item.default ? null : value)} />;
}

const OUTPUT_PRESETS = [8_000, 16_000, 32_000, 64_000];

function OutputLimit({ item, label, disabled, apply }: ControlProps & { item: RuntimeSetting }) {
  const tr = useT();
  const limit = Number(item.value);
  const options = [
    { value: "0", label: tr("web.setting.choice.llm.reasoning_effort.default") },
    ...OUTPUT_PRESETS.map((value) => ({
      value: String(value), label: tr("web.models.output_tokens", { count: `${value / 1000}k` }),
    })),
  ];
  const custom = async () => {
    const value = await promptDialog({
      title: tr("web.models.output_custom"),
      message: tr("web.models.output_custom_hint"),
      initial: limit ? String(limit) : "",
    });
    if (value !== null) apply(value.trim());
  };
  const valueLabel = options.find(({ value }) => value === String(limit))?.label
    ?? tr("web.models.output_tokens", { count: String(limit) });
  return <Select className="field-select" ariaLabel={label} disabled={disabled} value={String(limit)}
    align="end" matchWidth
    valueLabel={valueLabel} options={options} onChange={(value) => apply(value === "0" ? null : Number(value))}
    actions={["separator", { label: tr("web.models.output_custom"), onSelect: () => { void custom(); } }]} />;
}

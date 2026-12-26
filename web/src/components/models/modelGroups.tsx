import { formatTokens } from "../../numbers";
import type { CSSProperties, ReactNode } from "react";
import type { ModelOverview } from "../../types";
import { Icon } from "../ui/Icon";
import { formatUsd } from "../panels/settings/fields";
import { resolveCatalogModel } from "../panels/settings/modelCatalog";
import { providerBrand } from "../panels/settings/providerBrand";

/** One model as every picker shows it: the composer menu, role pickers and the switcher list. */
export type ModelRow = {
  /** The ref as given (what gets stored when picked). */
  ref: string;
  /** The catalog's ref when the model is in the catalog. */
  catalogRef?: string;
  name: string;
  /** "" when no provider could be told. */
  providerId: string;
  providerName: string;
  /** False only for a catalog model whose provider is not ready. */
  reachable: boolean;
  /** Catalog models only. Shown through modelHint. */
  contextWindow: number | null;
  price: { input: number; output: number } | null;
  /** The catalog marks it off (enabled === false). */
  disabled: boolean;
};

export type ModelGroup = { id: string; name: string; rows: ModelRow[] };

type Provider = { id: string; name: string; index: number; ready: boolean };

function providersOf(overview: ModelOverview | undefined): Provider[] {
  return (overview?.providers ?? []).map((item, index) => ({
    id: item.id, name: item.name, index, ready: item.status === "ready",
  }));
}

/**
 * Which provider a model belongs to: the catalog's answer, then a `provider/`
 * prefix, then a bare name that starts with a configured provider's id
 * (`deepseek-v4-flash`). An unconfigured prefix still names its own group.
 */
function rowFor(overview: ModelOverview | undefined, providers: Provider[], ref: string): ModelRow {
  const catalog = resolveCatalogModel(overview, ref);
  if (catalog) {
    return {
      ref, catalogRef: catalog.ref, name: catalog.name, providerId: catalog.provider,
      providerName: catalog.providerName, reachable: catalog.reachable,
      contextWindow: catalog.context_window, price: catalog.price,
      disabled: catalog.enabled === false,
    };
  }
  const slash = ref.indexOf("/");
  const prefix = slash > 0 ? ref.slice(0, slash) : "";
  const lower = ref.toLowerCase();
  const provider = prefix
    ? providers.find(({ id }) => id.toLowerCase() === prefix.toLowerCase())
    : providers.find(({ id }) => lower.startsWith(`${id.toLowerCase()}-`));
  return {
    ref, name: prefix ? ref.slice(slash + 1) : ref,
    providerId: provider?.id ?? prefix, providerName: provider?.name ?? prefix,
    reachable: true, contextWindow: null, price: null, disabled: false,
  };
}

/** "1.05M context · $0.66 / $1.98", or "" when the catalog knows neither. */
export function modelHint(row: Pick<ModelRow, "contextWindow" | "price">, tr: (key: string) => string): string {
  return [
    row.contextWindow ? `${formatTokens(row.contextWindow)} ${tr("web.model_menu.ctx")}` : "",
    row.price ? `${formatUsd(row.price.input)} / ${formatUsd(row.price.output)}` : "",
  ].filter(Boolean).join(" · ");
}

/** Rows for these refs, deduplicated, in the order given. */
export function modelRows(overview: ModelOverview | undefined, refs: readonly string[]): ModelRow[] {
  const providers = providersOf(overview);
  const seen = new Set<string>();
  const rows: ModelRow[] = [];
  for (const raw of refs) {
    const ref = raw.trim();
    if (!ref) continue;
    const row = rowFor(overview, providers, ref);
    const key = (row.catalogRef ?? ref).toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    rows.push(row);
  }
  return rows;
}

/**
 * Rows grouped by provider. Ready providers come first, in the configured
 * order; then providers that need setup; then unconfigured prefixes; then
 * models with no provider under `other`. Inside a group, catalog models keep
 * the catalog's order and the rest follow in the order given.
 */
export function groupModelRows(
  overview: ModelOverview | undefined, rows: readonly ModelRow[], other: string,
): ModelGroup[] {
  const providers = new Map(providersOf(overview).map((item) => [item.id, item]));
  const catalogIndex = new Map((overview?.models ?? []).map((model, index) => [model.ref, index]));
  const groups = new Map<string, ModelGroup>();
  for (const row of rows) {
    const id = row.providerId;
    const group = groups.get(id) ?? { id, name: id ? row.providerName || id : other, rows: [] };
    group.rows.push(row);
    groups.set(id, group);
  }
  const rank = (id: string) => {
    const provider = providers.get(id);
    if (provider) return (provider.ready ? 0 : 1_000) + provider.index;
    return id ? 2_000 : 3_000;
  };
  const position = (row: ModelRow) => row.catalogRef !== undefined ? catalogIndex.get(row.catalogRef) ?? 0 : Infinity;
  const ordered = [...groups.values()];
  ordered.sort((a, b) => rank(a.id) - rank(b.id));
  for (const group of ordered) {
    const given = new Map(group.rows.map((row, index) => [row, index]));
    group.rows.sort((a, b) => (position(a) - position(b)) || ((given.get(a) ?? 0) - (given.get(b) ?? 0)));
  }
  return ordered;
}

/** The provider's coloured letter; a plain chip icon when no provider is known. */
export function ProviderMark({ providerId, providerName, size = "sm" }: {
  providerId: string; providerName: string; size?: "sm" | "md";
}): ReactNode {
  if (!providerId) return <Icon name="cpu" size={15} />;
  const { mark, color } = providerBrand(providerId, providerName || providerId);
  return <span className={size === "sm" ? "pmark sm" : "pmark"} style={{ "--pc": color } as CSSProperties}
    aria-hidden title={providerName || providerId}>{mark}</span>;
}

/** A row's icon for menus. */
export const rowMark = (row: Pick<ModelRow, "providerId" | "providerName">) =>
  <ProviderMark providerId={row.providerId} providerName={row.providerName} />;

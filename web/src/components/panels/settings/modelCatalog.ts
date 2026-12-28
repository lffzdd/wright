import type { CatalogModelInfo, ModelOverview } from "../../../types";

export const MODEL_ROLES = ["llm.model", "llm.fast_model", "llm.plan_model", "llm.fallback_model", "llm.memory_model", "llm.review_model"];

/** Every setting that takes a chat model. */
export const CHAT_ROLES = [...MODEL_ROLES, "llm.compact_model"];

export type CatalogOption = CatalogModelInfo & {
  reachable: boolean;
  providerName: string;
  providerState: string;
};

function sortCatalog(options: CatalogOption[], providers: ModelOverview["providers"]) {
  const order = new Map(providers.map((item, index) => [item.id, index]));
  options.sort((a, b) => {
    if (a.reachable !== b.reachable) return a.reachable ? -1 : 1;
    return (order.get(a.provider) ?? 99) - (order.get(b.provider) ?? 99);
  });
}

/** Catalog rows for known refs, in provider order (shared by settings picker and composer menu). */
export function catalogForRefs(overview: ModelOverview | undefined, refs: readonly string[]): CatalogOption[] {
  if (!overview) return [];
  const providers = new Map(overview.providers.map((item, index) => [item.id, { ...item, index }]));
  const want = new Set(refs.map((ref) => ref.trim().toLowerCase()).filter(Boolean));
  const options = overview.models
    .filter((model) => want.has(model.ref.toLowerCase()) || want.has(model.name.toLowerCase()))
    .map((model) => {
      const provider = providers.get(model.provider);
      return {
        ...model,
        reachable: provider?.status === "ready",
        providerName: provider?.name ?? model.provider,
        providerState: provider?.status ?? "needs_key",
      };
    });
  sortCatalog(options, overview.providers);
  return options;
}

export function resolveCatalogModel(overview: ModelOverview | undefined, value: string): CatalogOption | undefined {
  if (!overview || !value) return undefined;
  const needle = value.toLowerCase();
  const named = overview.models.filter((model) => model.name.toLowerCase() === needle);
  const hit = overview.models.find((model) => model.ref.toLowerCase() === needle
    || `${model.provider}/${model.name}`.toLowerCase() === needle)
    ?? (named.length === 1 ? named[0] : undefined);
  if (!hit) return undefined;
  const provider = overview.providers.find((item) => item.id === hit.provider);
  return {
    ...hit,
    reachable: provider?.status === "ready",
    providerName: provider?.name ?? hit.provider,
    providerState: provider?.status ?? "needs_key",
  };
}

/** Whether two refs, however they are written, name one model. */
export function sameModel(overview: ModelOverview | undefined, first: string, second: string): boolean {
  if (!first || !second) return false;
  if (first.toLowerCase() === second.toLowerCase()) return true;
  const model = resolveCatalogModel(overview, first);
  return Boolean(model) && model?.ref === resolveCatalogModel(overview, second)?.ref;
}

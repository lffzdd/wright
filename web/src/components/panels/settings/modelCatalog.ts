import { useMemo } from "react";
import type { CatalogModelInfo, ModelOverview } from "../../../types";

export type CatalogOption = CatalogModelInfo & {
  reachable: boolean;
  providerName: string;
  providerState: string;
};

function sortCatalog(options: CatalogOption[], providers: ModelOverview["providers"]) {
  const order = new Map(providers.map((item, index) => [item.id, index]));
  options.sort((a, b) => {
    if (a.reachable !== b.reachable) return a.reachable ? -1 : 1;
    const delta = (order.get(a.provider) ?? 99) - (order.get(b.provider) ?? 99);
    if (delta) return delta;
    return Number(b.preset) - Number(a.preset);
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

export function useCatalogOptions(
  overview: ModelOverview | undefined, query: string, exclude: readonly string[],
): CatalogOption[] {
  return useMemo(() => {
    if (!overview) return [];
    const needle = query.trim().toLowerCase();
    const skip = new Set(exclude.map((name) => name.toLowerCase()));
    const providers = new Map(overview.providers.map((item, index) => [item.id, { ...item, index }]));
    const options = overview.models
      .filter((model) => !skip.has(model.ref.toLowerCase()))
      .filter((model) => !needle || model.ref.toLowerCase().includes(needle)
        || (providers.get(model.provider)?.name ?? "").toLowerCase().includes(needle))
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
  }, [overview, query, exclude]);
}

export function resolveCatalogModel(overview: ModelOverview | undefined, value: string): CatalogOption | undefined {
  if (!overview || !value) return undefined;
  const needle = value.toLowerCase();
  const hit = overview.models.find(
    (model) => model.ref.toLowerCase() === needle || model.name.toLowerCase() === needle,
  );
  if (!hit) return undefined;
  const provider = overview.providers.find((item) => item.id === hit.provider);
  return {
    ...hit,
    reachable: provider?.status === "ready",
    providerName: provider?.name ?? hit.provider,
    providerState: provider?.status ?? "needs_key",
  };
}
import { Cpu, SlidersHorizontal } from "@phosphor-icons/react";
import type { CSSProperties, ReactNode } from "react";
import { catalogForRefs } from "../panels/settings/modelCatalog";
import { providerBrand } from "../panels/settings/providerBrand";
import { formatTokens, formatUsd } from "../panels/settings/fields";
import type { MenuEntry } from "../ui/Menu";
import type { ModelOverview } from "../../types";
import { visibleModels } from "./visibleModels";

type Tr = (key: string) => string;

function modelHint(
  model: { context_window: number | null; price: { input: number; output: number } | null }, tr: Tr,
): string | undefined {
  const parts: string[] = [];
  if (model.context_window) parts.push(`${formatTokens(model.context_window)} ${tr("web.model_menu.ctx")}`);
  if (model.price) parts.push(`${formatUsd(model.price.input)} / ${formatUsd(model.price.output)}`);
  return parts.length ? parts.join(" · ") : undefined;
}

/** Loom-style model picker: provider headers, ctx/price hints, manage action. */
export function buildComposerModelMenu(
  models: string[],
  current: string,
  overview: ModelOverview | undefined,
  tr: Tr,
  pick: (ref: string) => void,
  onManage?: () => void,
): MenuEntry[] {
  // The current model is shown even when it cannot be used now, but only offered models can be picked.
  const listed = visibleModels(models, current);
  const offered = new Set(models.map((id) => id.trim().toLowerCase()));
  const unavailable = tr("web.models.choice_unavailable");
  const catalog = catalogForRefs(overview, listed);
  const covered = new Set(catalog.flatMap((row) => [row.ref.toLowerCase(), row.name.toLowerCase()]));
  const extras = listed.filter((id) => !covered.has(id.toLowerCase()));
  const entries: MenuEntry[] = [];
  let provider = "";

  for (const row of catalog) {
    if (row.provider !== provider) {
      provider = row.provider;
      entries.push({ section: row.providerName });
    }
    const usable = row.reachable && (offered.has(row.ref.toLowerCase()) || offered.has(row.name.toLowerCase()));
    entries.push({
      label: row.name,
      hint: usable ? modelHint(row, tr) : unavailable,
      icon: <Cpu size={15} aria-hidden />,
      checked: row.ref === current || row.name === current,
      disabled: !usable,
      onSelect: () => pick(row.ref),
    });
  }
  // Models the catalog does not know still group under their provider prefix.
  // Ones without a prefix go last, under their own header when anything above has one.
  let extraProvider: string | undefined;
  const prefixOf = (id: string) => (id.indexOf("/") > 0 ? id.slice(0, id.indexOf("/")) : "");
  for (const id of [...extras.filter(prefixOf), ...extras.filter((item) => !prefixOf(item))]) {
    const prefix = prefixOf(id);
    const slash = prefix.length;
    const newGroup = prefix !== extraProvider && !(prefix && prefix === provider);
    if (newGroup && (prefix || entries.length)) {
      entries.push({ section: prefix || tr("web.model_menu.other") });
    }
    extraProvider = prefix;
    const usable = offered.has(id.toLowerCase());
    entries.push({
      label: prefix ? id.slice(slash + 1) : id, checked: id === current, onSelect: () => pick(id),
      ...(usable ? {} : { hint: unavailable, disabled: true }),
    });
  }
  if (!entries.length) entries.push({ section: tr("web.model_menu.empty") });
  if (onManage) {
    entries.push("separator", {
      label: tr("web.settings.manage_models"),
      icon: <SlidersHorizontal size={15} aria-hidden />,
      onSelect: onManage,
    });
  }
  return entries;
}

export function modelTriggerLeading(overview: ModelOverview | undefined, value: string): ReactNode {
  const row = catalogForRefs(overview, value ? [value] : [])[0];
  if (!row) return null;
  const { mark, color } = providerBrand(row.provider, row.providerName);
  return <span className="pmark sm" style={{ "--pc": color } as CSSProperties} aria-hidden title={row.providerName}>{mark}</span>;
}
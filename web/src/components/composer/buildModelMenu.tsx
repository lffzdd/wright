import { SlidersHorizontal } from "@phosphor-icons/react";
import type { ReactNode } from "react";
import { groupModelRows, modelHint, modelRows, ProviderMark, rowMark } from "../models/modelGroups";
import { catalogForRefs } from "../panels/settings/modelCatalog";
import type { MenuEntry } from "../ui/Menu";
import type { ModelOverview } from "../../types";
import { visibleModels } from "./visibleModels";

type Tr = (key: string) => string;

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
  const offered = new Set(models.map((id) => id.trim().toLowerCase()));
  const unavailable = tr("web.models.choice_unavailable");
  const rows = modelRows(overview, visibleModels(models, current));
  const entries: MenuEntry[] = [];
  for (const group of groupModelRows(overview, rows, tr("web.model_menu.other"))) {
    entries.push({ section: group.name });
    for (const row of group.rows) {
      const usable = row.reachable && [row.ref, row.catalogRef ?? "", row.name]
        .some((id) => id && offered.has(id.toLowerCase()));
      entries.push({
        label: row.name,
        hint: usable ? modelHint(row, tr) || undefined : unavailable,
        icon: rowMark(row),
        checked: [row.ref, row.catalogRef, row.name].includes(current),
        disabled: !usable,
        onSelect: () => pick(row.catalogRef ?? row.ref),
      });
    }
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
  return <ProviderMark providerId={row.provider} providerName={row.providerName} />;
}
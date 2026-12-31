import type { CSSProperties } from "react";
import { useT } from "../../../i18n";
import type { ModelOverview } from "../../../types";
import { Icon } from "../../ui/Icon";
import { MenuButton, type MenuEntry } from "../../ui/Menu";
import { groupModelRows, modelHint, modelRows, rowMark } from "../../models/modelGroups";
import { resolveCatalogModel } from "./modelCatalog";
import { providerBrand } from "./providerBrand";

/** Picks the model of one role, whatever its kind. `choices`: what can take it, by default the chat models. */
export function ModelRolePicker({
  label, value, displayName, empty, off = false, detail, overview, choices, none, disabled, apply, actions, onManage,
}: {
  label: string; value: string; displayName?: string; empty: string;
  /** `empty` means that no model is used, not that it follows another. */
  off?: boolean; detail?: string; overview?: ModelOverview;
  choices?: string[];
  /** Said in the menu when there is no model to choose. */
  none?: string;
  /** Opens the list of providers. */
  onManage?: () => void;
  disabled: boolean; apply: (value: string | null) => void; actions: MenuEntry[];
}) {
  const tr = useT();
  const current = resolveCatalogModel(overview, value);
  const shown = value && !displayName ? modelRows(overview, [value])[0] : undefined;
  const brand = shown?.providerId ? providerBrand(shown.providerId, shown.providerName) : null;
  const menuItems = (): MenuEntry[] => {
    const items: MenuEntry[] = [];
    if (empty) items.push({
      label: empty, checked: !value, icon: <Icon name={off ? "x" : "undo"} size={15} />, onSelect: () => apply(null),
    }, "separator");

    const groups = groupModelRows(overview, modelRows(overview, choices ?? overview?.role_choices ?? []), tr("web.models.other_choices"));
    for (const group of groups) {
      items.push({ section: group.name }, ...group.rows.map((row): MenuEntry => ({
        label: row.name, hint: modelHint(row, tr) || undefined,
        checked: row.ref === value || Boolean(row.catalogRef && row.catalogRef === current?.ref),
        icon: rowMark(row), onSelect: () => apply(row.ref),
      })));
    }
    if (!groups.length) items.push({ section: none ?? tr("web.models.no_available") });
    items.push("separator", ...actions);
    if (overview && onManage) items.push({
      label: tr("web.settings.manage_models"), icon: <Icon name="sliders" size={15} />, onSelect: onManage,
    });
    if (items.at(-1) === "separator") items.pop();
    return items;
  };
  const emptyIcon = off ? "x" : "undo";
  const noBrandIcon = value ? "cpu" : emptyIcon;
  const contents = <>
    <span aria-hidden="true" className={`pmark${brand ? "" : " none"}`}
      style={brand ? { "--pc": brand.color } as CSSProperties : undefined}>
      {brand?.mark ?? <Icon name={noBrandIcon} size={12} />}
    </span>
    <span className="mp-main">
      <span className="mp-name">{displayName ?? shown?.name ?? (empty || tr("web.runtime.empty"))}</span>
      <span className="mp-sub">{shown?.providerId ? [shown.providerName, modelHint(shown, tr)].filter(Boolean).join(" · ") : detail}</span>
    </span>
    <Icon name="chevDown" size={14} className="mp-caret" />
  </>;
  const trigger = disabled
    ? <button type="button" className="mpick" aria-label={label} disabled>{contents}</button>
    : <MenuButton label={label} className="mpick" items={menuItems} matchWidth="exact">{contents}</MenuButton>;
  return <div className="model-role-picker">{trigger}</div>;
}

import type { CSSProperties } from "react";
import { useT } from "../../../i18n";
import type { ModelOverview } from "../../../types";
import { Icon } from "../../ui/Icon";
import { MenuButton, type MenuEntry } from "../../ui/Menu";
import { groupModelRows, modelHint, modelRows, rowMark } from "../../models/modelGroups";
import { resolveCatalogModel } from "./modelCatalog";
import { providerBrand } from "./providerBrand";

export function ModelRolePicker({ label, value, empty, detail, overview, disabled, apply, actions }: {
  label: string; value: string; empty: string; detail?: string; overview?: ModelOverview;
  disabled: boolean; apply: (value: string | null) => void; actions: MenuEntry[];
}) {
  const tr = useT();
  const current = resolveCatalogModel(overview, value);
  const shown = value ? modelRows(overview, [value])[0] : undefined;
  const brand = shown?.providerId ? providerBrand(shown.providerId, shown.providerName) : null;
  const menuItems = (): MenuEntry[] => {
    const items: MenuEntry[] = [];
    if (empty) items.push({
      label: empty, checked: !value, icon: <Icon name="undo" size={15} />, onSelect: () => apply(null),
    }, "separator");

    const groups = groupModelRows(overview, modelRows(overview, overview?.role_choices ?? []), tr("web.models.other_choices"));
    for (const group of groups) {
      items.push({ section: group.name }, ...group.rows.map((row): MenuEntry => ({
        label: row.name, hint: modelHint(row, tr) || undefined,
        checked: row.ref === value || Boolean(row.catalogRef && row.catalogRef === current?.ref),
        icon: rowMark(row), onSelect: () => apply(row.ref),
      })));
    }
    if (!groups.length) items.push({ section: tr("web.models.no_available") });
    // The provider list is on the Models page only.
    if (overview && document.getElementById("settings-providers")) items.push("separator", {
      label: tr("web.settings.manage_models"), icon: <Icon name="sliders" size={15} />,
      onSelect: () => document.getElementById("settings-providers")?.scrollIntoView?.({ block: "start" }),
    });
    if (actions.length) items.push("separator", ...actions);
    return items;
  };
  const contents = <>
    <span aria-hidden="true" className={`pmark${brand ? "" : " none"}`}
      style={brand ? { "--pc": brand.color } as CSSProperties : undefined}>
      {brand?.mark ?? <Icon name={value ? "cpu" : "undo"} size={12} />}
    </span>
    <span className="mp-main">
      <span className="mp-name">{shown?.name ?? (empty || tr("web.runtime.empty"))}</span>
      <span className="mp-sub">{shown?.providerId ? [shown.providerName, modelHint(shown, tr)].filter(Boolean).join(" · ") : detail}</span>
    </span>
    <Icon name="chevDown" size={14} className="mp-caret" />
  </>;
  const trigger = disabled
    ? <button type="button" className="mpick" aria-label={label} disabled>{contents}</button>
    : <MenuButton label={label} className="mpick" items={menuItems} matchWidth="exact">{contents}</MenuButton>;
  return <div className="model-role-picker">{trigger}</div>;
}

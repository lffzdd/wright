import type { CSSProperties } from "react";
import { useT } from "../../../i18n";
import type { ModelOverview } from "../../../types";
import { Icon } from "../../ui/Icon";
import { MenuButton, type MenuEntry } from "../../ui/Menu";
import { modelMeta, resolveCatalogModel } from "./modelCatalog";
import { providerBrand } from "./providerBrand";

export function ModelRolePicker({ label, value, empty, detail, overview, disabled, apply, actions }: {
  label: string; value: string; empty: string; detail?: string; overview?: ModelOverview;
  disabled: boolean; apply: (value: string | null) => void; actions: MenuEntry[];
}) {
  const tr = useT();
  const current = resolveCatalogModel(overview, value);
  const brand = current ? providerBrand(current.provider, current.providerName) : null;
  const menuItems = (): MenuEntry[] => {
    const items: MenuEntry[] = [];
    if (empty) items.push({
      label: empty, checked: !value, icon: <Icon name="undo" size={15} />, onSelect: () => apply(null),
    }, "separator");

    const groups = new Map<string, MenuEntry[]>();
    for (const ref of overview?.role_choices ?? []) {
      const model = resolveCatalogModel(overview, ref);
      const provider = model?.providerName ?? overview?.providers.find(({ id }) => ref.startsWith(`${id}/`))?.name;
      const group = provider ?? tr("web.models.other_choices");
      const entries = groups.get(group) ?? [];
      entries.push({
        label: model?.name ?? ref, hint: model && modelMeta(model),
        checked: ref === value || Boolean(model && model.ref === current?.ref),
        icon: <Icon name="cpu" size={15} />, onSelect: () => apply(ref),
      });
      groups.set(group, entries);
    }
    for (const [section, entries] of groups) items.push({ section }, ...entries);
    if (!groups.size) items.push({ section: tr("web.models.no_available") });
    if (overview) items.push("separator", {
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
      <span className="mp-name">{current?.name ?? (value || empty || tr("web.runtime.empty"))}</span>
      <span className="mp-sub">{current ? [current.providerName, modelMeta(current)].filter(Boolean).join(" · ") : detail}</span>
    </span>
    <Icon name="chevDown" size={14} className="mp-caret" />
  </>;
  const trigger = disabled
    ? <button type="button" className="mpick" aria-label={label} disabled>{contents}</button>
    : <MenuButton label={label} className="mpick" items={menuItems} matchWidth="exact">{contents}</MenuButton>;
  return <div className="model-role-picker">{trigger}</div>;
}

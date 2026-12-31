import { useT } from "../../../i18n";
import { MenuButton, type MenuEntry } from "../../ui/Menu";
import { Icon } from "../../ui/Icon";
import type { SectionContext } from "./entries";
import { sameModel } from "./modelCatalog";
import { display } from "./useRuntimeSettings";

/** What a model is used for: a menu on its row in the provider's list, beside the pickers of the first tab. */
export function UseFor({ ctx, name, value, roles, required = [], disabled = false, more = [] }: {
  ctx: SectionContext; name: string; value: string; roles: readonly string[];
  /** Roles that always have a model, so choosing the current one again leaves it. */
  required?: readonly string[];
  disabled?: boolean;
  /** What else can be done with the model, at the end of the menu. */
  more?: MenuEntry[];
}) {
  const tr = useT();
  const overview = ctx.runtime.view?.models;
  const items = roles.flatMap((key): MenuEntry[] => {
    const item = ctx.runtime.item(key);
    if (!item) return [];
    const checked = sameModel(overview, display(item.value), value);
    return [{
      label: tr(`web.setting.${key}`), checked, disabled: item.env_override,
      onSelect: () => {
        if (checked && required.includes(key)) return;
        void ctx.runtime.save(key, checked ? null : value, "user");
      },
    }];
  });
  if (!items.length && !more.length) return null;
  const label = tr("web.models.use_for", { name });
  const uses: MenuEntry[] = items.length && !disabled ? [{ section: tr("web.models.use_for_title") }, ...items] : [];
  if (disabled && !more.length) return <button type="button" className="icon-button" aria-label={label} disabled><Icon name="dots" size={15} /></button>;
  return <MenuButton label={label} items={[...uses, ...(uses.length && more.length ? ["separator" as const] : []), ...more]}>
    <Icon name="dots" size={15} />
  </MenuButton>;
}

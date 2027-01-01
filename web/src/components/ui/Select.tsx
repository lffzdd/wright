import { useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Icon } from "./Icon";

function toMenuItems(options: SelectOption[], value: string, onChange: (value: string) => void): MenuEntry[] {
  return options.map((option) => ({
    label: option.label,
    hint: option.hint,
    icon: option.icon,
    disabled: option.disabled,
    checked: option.value === value,
    onSelect: () => { if (option.value !== value) onChange(option.value); },
  }));
}
import { MenuPopover, rectOf, type Anchor, type MenuEntry, type MenuHeaderAction } from "./Menu";
import type { MenuPlacement } from "./menuPosition";

export type SelectOption = { value: string; label: string; hint?: string; icon?: ReactNode; disabled?: boolean };

/** Styled replacement for a native `<select>`: a trigger button plus the shared floating menu. */
export function Select({
  value, options = [], onChange, ariaLabel, labelledBy, title, disabled = false,
  className = "", wide = false, placeholder, actions = [], menuHeader, menuHeaderAction, menuFooter,
  align = "start", placement = "auto", matchWidth = false, menuItems, menuClass = "", menuKey, search, onPrepare, valueLabel, valueSuffix, leading,
}: {
  value: string;
  options?: SelectOption[];
  onChange: (value: string) => void;
  ariaLabel?: string;
  labelledBy?: string;
  title?: string;
  disabled?: boolean;
  className?: string;
  wide?: boolean;
  placeholder?: string;
  actions?: MenuEntry[];
  menuHeader?: string;
  menuHeaderAction?: MenuHeaderAction;
  menuFooter?: ReactNode;
  align?: "start" | "end";
  placement?: MenuPlacement;
  matchWidth?: boolean | "exact";
  /** Full menu rows (e.g. grouped models). When set, `options` is only used for the trigger fallback. */
  menuItems?: MenuEntry[];
  menuClass?: string;
  /** A new one opens the menu anew, for rows that came later and need another place. */
  menuKey?: string;
  /** What the field says that narrows the rows by name. */
  search?: string;
  /** The menu may open soon: time to read what it will show. */
  onPrepare?: () => void;
  valueLabel?: string;
  /** Shown in full after the value, which gives way when there is little room. */
  valueSuffix?: string;
  leading?: ReactNode;
}) {
  const trigger = useRef<HTMLButtonElement>(null);
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  const close = useRef((restoreFocus: boolean) => {
    setAnchor(null);
    if (restoreFocus) trigger.current?.focus();
  }).current;
  const current = options.find((option) => option.value === value);
  const items = menuItems ?? [...toMenuItems(options, value, onChange), ...actions];
  const shown = valueLabel ?? current?.label ?? placeholder ?? value;
  const open = () => { onPrepare?.(); if (trigger.current) setAnchor(rectOf(trigger.current)); };
  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") { event.preventDefault(); open(); }
  };
  return <>
    <button
      ref={trigger}
      type="button"
      className={`select-trigger${className ? ` ${className}` : ""}`}
      aria-label={labelledBy ? undefined : ariaLabel}
      aria-labelledby={labelledBy}
      aria-haspopup="menu"
      aria-expanded={anchor !== null}
      title={title}
      disabled={disabled}
      onKeyDown={onKeyDown}
      onPointerEnter={onPrepare}
      onClick={(event) => {
        event.stopPropagation();
        if (anchor) setAnchor(null); else open();
      }}
    >
      {leading ?? (current?.icon ? <span className="select-icon ic" aria-hidden="true">{current.icon}</span> : null)}
      <span className="select-value">{shown}</span>
      {valueSuffix && <span className="select-suffix">{valueSuffix}</span>}
      <Icon name="chevDown" className="select-caret" size={14} />
    </button>
    {anchor && <MenuPopover
      key={menuKey}
      search={search}
      anchor={anchor}
      anchorRef={trigger}
      align={align}
      header={menuHeader}
      headerAction={menuHeaderAction}
      footer={menuFooter}
      placement={placement}
      matchWidth={matchWidth}
      wide={wide}
      className={`select-popover${menuClass ? ` ${menuClass}` : ""}`}
      label={ariaLabel}
      onClose={close}
      items={items}
    />}
  </>;
}

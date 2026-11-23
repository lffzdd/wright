import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./Icon";
import { placeMenu, type MenuPlacement } from "./menuPosition";

export type MenuEntry = {
  label: string;
  onSelect: () => void;
  icon?: ReactNode;
  hint?: string;
  danger?: boolean;
  disabled?: boolean;
  /** Set for single-choice menus; renders a radio item. */
  checked?: boolean;
} | "separator" | { section: string };

export type Anchor = { left: number; right: number; top: number; bottom: number };

/** A small floating menu positioned next to an anchor rect or a pointer position. */
export function MenuPopover({ anchor, items, onClose, label, header, align = "end", placement = "auto", wide = false, className = "", matchWidth = false }: {
  anchor: Anchor;
  items: MenuEntry[];
  onClose: (restoreFocus: boolean) => void;
  label?: string;
  /** Loom `.menu-h` line above items (e.g. "Permission mode · ⇧Tab"). */
  header?: string;
  align?: "start" | "end";
  placement?: MenuPlacement;
  wide?: boolean;
  className?: string;
  /** Make the menu at least as wide as the anchor (form fields); composer menus leave this off. */
  matchWidth?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<{ left: number; top: number } | null>(null);
  const [shown, setShown] = useState(false);
  useLayoutEffect(() => {
    const node = ref.current;
    if (!node) return;
    const rect = node.getBoundingClientRect();
    setPosition(placeMenu(anchor, rect, align, placement));
  }, [anchor, align, placement]);
  useEffect(() => {
    if (!position) { setShown(false); return; }
    const frame = window.requestAnimationFrame(() => setShown(true));
    return () => { window.cancelAnimationFrame(frame); setShown(false); };
  }, [position]);
  useEffect(() => {
    const first = ref.current?.querySelector<HTMLButtonElement>('button[aria-checked="true"]:not(:disabled)')
      ?? ref.current?.querySelector<HTMLButtonElement>("button:not(:disabled)");
    first?.focus({ preventScroll: true });
    first?.scrollIntoView?.({ block: "nearest" });
    const closeOutside = (event: PointerEvent) => {
      if (!ref.current?.contains(event.target as Node)) onClose(false);
    };
    const closeOnResize = () => onClose(false);
    window.addEventListener("pointerdown", closeOutside, true);
    window.addEventListener("resize", closeOnResize);
    return () => {
      window.removeEventListener("pointerdown", closeOutside, true);
      window.removeEventListener("resize", closeOnResize);
    };
  }, [onClose]);
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const buttons = [...(ref.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? [])];
    const index = buttons.indexOf(document.activeElement as HTMLButtonElement);
    const move = (next: number) => { event.preventDefault(); buttons[(next + buttons.length) % buttons.length]?.focus(); };
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); onClose(true); }
    else if (event.key === "ArrowDown") move(index + 1);
    else if (event.key === "ArrowUp") move(index - 1);
    else if (event.key === "Home") move(0);
    else if (event.key === "End") move(buttons.length - 1);
    else if (event.key === "Tab") onClose(false);
  };
  return createPortal(<div
    ref={ref}
    className={`menu-popover menu${wide ? " wide" : ""}${shown ? " show" : ""}${className ? ` ${className}` : ""}`}
    data-placement={placement}
    role="menu"
    aria-label={label}
    style={{
      ...(position ? { left: position.left, top: position.top } : { left: anchor.left, top: anchor.bottom + 6, visibility: "hidden" as const }),
      ...(matchWidth ? { minWidth: Math.round(anchor.right - anchor.left) } : {}),
    }}
    onKeyDown={onKeyDown}
    onClick={(event) => event.stopPropagation()}
    onContextMenu={(event) => event.preventDefault()}
  >
    {header ? <div className="menu-h">{header}</div> : null}
    {items.map((item, index) => {
      if (item === "separator") {
        return <div className="menu-separator menu-sep" role="separator" key={`separator-${index}`} />;
      }
      if ("section" in item) return <div className="menu-h" key={`section-${index}-${item.section}`}>{item.section}</div>;
      return <button
        type="button"
        key={`${index}-${item.label}`}
        role={item.checked === undefined ? "menuitem" : "menuitemradio"}
        aria-checked={item.checked === undefined ? undefined : item.checked}
        className={`menu-item${item.danger ? " danger" : ""}${item.hint ? " has-hint" : ""}`}
        disabled={item.disabled}
        onClick={() => { onClose(true); item.onSelect(); }}
      >
        {item.icon ? <span className="menu-icon ic">{item.icon}</span> : null}
        <span className="menu-copy mi-main"><span className="menu-label">{item.label}</span>
          {item.hint && <small className="menu-hint">{item.hint}</small>}</span>
        {item.checked && <span className="menu-check mi-check"><Icon name="check" size={14} strokeWidth={2.2} /></span>}
      </button>;
    })}
  </div>, document.body);
}

export function rectOf(element: Element): Anchor {
  const { left, right, top, bottom } = element.getBoundingClientRect();
  return { left, right, top, bottom };
}

/** A trigger button that opens a {@link MenuPopover}. */
export function MenuButton({ label, items, children, className = "icon-button", align = "end", wide = false, title }: {
  label: string;
  items: MenuEntry[] | (() => MenuEntry[]);
  children: ReactNode;
  className?: string;
  align?: "start" | "end";
  wide?: boolean;
  title?: string;
}) {
  const trigger = useRef<HTMLButtonElement>(null);
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  const close = useRef((restoreFocus: boolean) => {
    setAnchor(null);
    if (restoreFocus) trigger.current?.focus();
  }).current;
  return <>
    <button
      ref={trigger}
      type="button"
      className={className}
      aria-label={label}
      title={title}
      aria-haspopup="menu"
      aria-expanded={anchor !== null}
      onClick={(event) => {
        event.stopPropagation();
        const rect = rectOf(event.currentTarget);
        setAnchor((current) => current ? null : rect);
      }}
    >{children}</button>
    {anchor && <MenuPopover anchor={anchor} items={typeof items === "function" ? items() : items} onClose={close} label={label} align={align} wide={wide} />}
  </>;
}

/** Right-click support: spread `onContextMenu` on the target and render `menu`. */
export function useContextMenu(items: () => MenuEntry[], label?: string) {
  const [point, setPoint] = useState<Anchor | null>(null);
  const close = useRef(() => setPoint(null)).current;
  return {
    onContextMenu: (event: MouseEvent) => {
      event.preventDefault();
      setPoint({ left: event.clientX, right: event.clientX, top: event.clientY, bottom: event.clientY });
    },
    menu: point ? <MenuPopover anchor={point} items={items()} onClose={close} label={label} align="start" /> : null,
  };
}

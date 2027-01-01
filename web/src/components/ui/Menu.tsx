import {
  useEffect, useLayoutEffect, useRef, useState,
  type KeyboardEvent, type MouseEvent, type ReactNode, type RefObject,
} from "react";
import { createPortal } from "react-dom";
import { Icon } from "./Icon";
import { placeMenu, type MenuPlacement } from "./menuPosition";

export type MenuAction = {
  label: string;
  /** Missing for a line that only tells something. */
  onSelect?: () => void;
  icon?: ReactNode;
  hint?: string;
  danger?: boolean;
  disabled?: boolean;
  /** Other words the search finds it by. */
  terms?: string;
  /** The CSS fonts to write the label in. */
  face?: string;
  /** At the end of the row, such as its shortcut. */
  end?: ReactNode;
  /** Set for single-choice menus; renders a radio item. */
  checked?: boolean;
  /** Set for a switch. The menu stays open when it is used. */
  on?: boolean;
};

export type MenuEntry = MenuAction | "separator" | { section: string };

export type MenuHeaderAction = { label: string; icon: ReactNode; onSelect: () => void };

export type Anchor = { left: number; right: number; top: number; bottom: number };

/** A small floating menu positioned next to an anchor rect or a pointer position. */
export function MenuPopover({
  anchor, anchorRef, items, onClose, label, header, headerAction, footer,
  align = "end", placement = "auto", wide = false, className = "", matchWidth = false, search, whenNew, pinned,
}: {
  anchor: Anchor;
  /** Trigger element to exclude from outside-click dismissal so clicking it toggles cleanly. */
  anchorRef?: RefObject<HTMLElement | null>;
  items: MenuEntry[];
  onClose: (restoreFocus: boolean) => void;
  label?: string;
  /** Loom `.menu-h` line above items (e.g. "Permission mode · ⇧Tab"). */
  header?: string;
  /** A button at the end of the header line. */
  headerAction?: MenuHeaderAction;
  /** Stays in view below the items, which then scroll on their own. */
  footer?: ReactNode;
  align?: "start" | "end";
  placement?: MenuPlacement;
  wide?: boolean;
  className?: string;
  /** A field above the items that narrows them by name; this is what it says while empty. */
  search?: string;
  /** Offered at the end when what was typed is not the name of an item. */
  whenNew?: (typed: string) => MenuEntry;
  /** Stay in view below the items, and are not narrowed. */
  pinned?: MenuEntry[];
  /** Use the anchor as a minimum width, or match its width exactly. */
  matchWidth?: boolean | "exact";
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<{ left: number; top: number } | null>(null);
  const [shown, setShown] = useState(false);
  const [query, setQuery] = useState("");
  useLayoutEffect(() => {
    const node = ref.current;
    if (!node) return;
    const rect = node.getBoundingClientRect();
    setPosition(placeMenu(anchor, rect, align, placement));
  }, [anchor, align, placement, matchWidth]);
  useEffect(() => {
    if (!position) { setShown(false); return; }
    const frame = window.requestAnimationFrame(() => setShown(true));
    return () => { window.cancelAnimationFrame(frame); setShown(false); };
  }, [position]);
  // Until it has its place it is hidden, and what is hidden cannot take the focus.
  const placed = position !== null;
  useEffect(() => {
    if (!placed) return;
    const first = ref.current?.querySelector<HTMLInputElement>(".menu-search input")
      ?? ref.current?.querySelector<HTMLButtonElement>('button[aria-checked="true"]:not(:disabled)')
      ?? ref.current?.querySelector<HTMLButtonElement>("button:not(:disabled, .menu-head-action)");
    first?.focus({ preventScroll: true });
    first?.scrollIntoView?.({ block: "nearest" });
  }, [placed]);
  useEffect(() => {
    const closeOutside = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!ref.current?.contains(target) && !anchorRef?.current?.contains(target)) onClose(false);
    };
    const closeOnResize = () => onClose(false);
    const closeOnScroll = (event: Event) => {
      const target = event.target;
      if (ref.current?.contains(target as Node)) return;
      const anchorEl = anchorRef?.current;
      if (target instanceof Node && target !== document) {
        if (anchorEl && !target.contains(anchorEl)) return;
        if (!anchorEl && target instanceof HTMLElement
          && target.closest(".conversation-scroll, .terminal-panel, .subagent-detail")) return;
      }
      onClose(false);
    };
    window.addEventListener("pointerdown", closeOutside, true);
    window.addEventListener("resize", closeOnResize);
    window.addEventListener("scroll", closeOnScroll, true);
    return () => {
      window.removeEventListener("pointerdown", closeOutside, true);
      window.removeEventListener("resize", closeOnResize);
      window.removeEventListener("scroll", closeOnScroll, true);
    };
  }, [anchorRef, onClose]);
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const buttons = [...(ref.current?.querySelectorAll<HTMLElement>("button:not(:disabled), input:not(:disabled)") ?? [])];
    const index = buttons.indexOf(document.activeElement as HTMLElement);
    const move = (next: number) => {
      event.preventDefault();
      buttons[(next + buttons.length) % buttons.length]?.focus();
    };
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); onClose(true); }
    else if (event.key === "ArrowDown") move(index + 1);
    else if (event.key === "ArrowUp") move(index - 1);
    else if (event.target instanceof HTMLInputElement && event.key !== "Tab") return;
    else if (event.key === "Home") move(0);
    else if (event.key === "End") move(buttons.length - 1);
    else if (event.key === "Tab") onClose(false);
  };
  const wanted = query.trim().toLowerCase();
  const found = wanted
    ? items.filter((item) => item !== "separator" && "label" in item && `${item.label} ${item.terms ?? ""}`.toLowerCase().includes(wanted))
    : items;
  const typed = query.trim();
  const isNew = typed && !items.some((item) => item !== "separator" && "label" in item && item.label === typed);
  const row = (item: MenuEntry, index: number) => {
    if (item === "separator") {
      return <div className="menu-separator menu-sep" role="separator" key={`separator-${index}`} />;
    }
    if ("section" in item) return <div className="menu-h" key={`section-${index}-${item.section}`}>{item.section}</div>;
    const { onSelect } = item;
    return <MenuItem key={`${index}-${item.label}`} item={item} end={item.end} role={roleOf(item)}
      onClick={onSelect && (() => { if (item.on === undefined) onClose(true); onSelect(); })} />;
  };
  const rows = [...found, ...whenNew && isNew ? [whenNew(typed)] : []].map(row);
  const scrolls = Boolean(footer || search || pinned);
  return createPortal(<div
    ref={ref}
    className={`menu-popover menu${wide ? " wide" : ""}${shown ? " show" : ""}${scrolls ? " with-footer" : ""}${className ? ` ${className}` : ""}`}
    data-placement={placement}
    data-match-width={matchWidth === "exact" ? "exact" : undefined}
    role="menu"
    aria-label={label}
    style={{
      ...(position ? { left: position.left, top: position.top } : { left: anchor.left, top: anchor.bottom + 6, visibility: "hidden" as const }),
      ...(matchWidth === true ? { minWidth: anchor.right - anchor.left } : {}),
      ...(matchWidth === "exact" ? { width: anchor.right - anchor.left } : {}),
    }}
    onKeyDown={onKeyDown}
    onClick={(event) => event.stopPropagation()}
    onContextMenu={(event) => event.preventDefault()}
  >
    {header && !headerAction ? <div className="menu-h">{header}</div> : null}
    {headerAction && <div className="menu-h menu-head"><span>{header}</span>
      <button type="button" className="icon-button menu-head-action" aria-label={headerAction.label} title={headerAction.label}
        onClick={() => { onClose(true); headerAction.onSelect(); }}>{headerAction.icon}</button></div>}
    {search && <label className="menu-search"><Icon name="search" size={14} />
      <input type="search" value={query} aria-label={search} placeholder={search} onChange={(event) => setQuery(event.target.value)} /></label>}
    {scrolls ? <div className="menu-scroll">{rows}</div> : rows}
    {pinned && <div className="menu-pinned">{pinned.map(row)}</div>}
    {footer}
  </div>, document.body);
}

function roleOf(item: MenuAction) {
  if (item.on !== undefined) return "menuitemcheckbox";
  return item.checked === undefined ? "menuitem" : "menuitemradio";
}

/** Shared option appearance for menus and selection panels. */
export function MenuItem({ item, role, onClick, end }: {
  item: Omit<MenuAction, "onSelect">;
  role?: "menuitem" | "menuitemradio" | "menuitemcheckbox";
  onClick?: () => void;
  end?: ReactNode;
}) {
  const className = `menu-item${item.danger ? " danger" : ""}${item.hint ? " has-hint" : ""}`;
  const contents = <>
    {item.icon ? <span className="menu-icon ic">{item.icon}</span> : null}
    <span className="menu-copy mi-main"><span className="menu-label" style={item.face ? { fontFamily: item.face } : undefined}>{item.label}</span>
      {item.hint && <small className="menu-hint">{item.hint}</small>}</span>
    {item.checked && <span className="menu-check mi-check"><Icon name="check" size={14} strokeWidth={2.2} /></span>}
    {end}
    {item.on !== undefined && <span className="switch tgl sm menu-switch" aria-hidden="true" data-on={item.on || undefined}><span /></span>}
  </>;
  if (!onClick) return <div className={`${className} menu-item-static`}>{contents}</div>;
  return <button type="button" role={role} aria-checked={item.on ?? item.checked} className={className}
    disabled={item.disabled} onClick={onClick}>{contents}</button>;
}

export function rectOf(element: Element): Anchor {
  const { left, right, top, bottom } = element.getBoundingClientRect();
  return { left, right, top, bottom };
}

/** A trigger button that opens a {@link MenuPopover}. */
export function MenuButton({
  label, items, children, className = "icon-button", align = "end", wide = false, matchWidth = false, title, tip,
  tipPos, header, disabled, search, whenNew, pinned, onOpen, menuClass,
}: {
  label: string;
  menuClass?: string;
  items: MenuEntry[] | (() => MenuEntry[]);
  children: ReactNode;
  className?: string;
  align?: "start" | "end";
  wide?: boolean;
  matchWidth?: boolean | "exact";
  title?: string;
  tip?: string;
  tipPos?: "top" | "bottom";
  header?: string;
  disabled?: boolean;
  search?: string;
  whenNew?: (typed: string) => MenuEntry;
  pinned?: MenuEntry[];
  onOpen?: () => void;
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
      disabled={disabled}
      aria-label={label}
      title={tip ? undefined : title}
      data-tip={tip}
      data-tip-pos={tip ? tipPos : undefined}
      aria-haspopup="menu"
      aria-expanded={anchor !== null}
      onClick={(event) => {
        event.stopPropagation();
        const rect = rectOf(event.currentTarget);
        if (!anchor) onOpen?.();
        setAnchor((current) => current ? null : rect);
      }}
    >{children}</button>
    {anchor && <MenuPopover anchor={anchor} anchorRef={trigger} items={typeof items === "function" ? items() : items}
      onClose={close} label={label} align={align} wide={wide} matchWidth={matchWidth}
      header={header} search={search} whenNew={whenNew} pinned={pinned} className={menuClass} />}
  </>;
}

/** Right-click support: spread `onContextMenu` on the target and render `menu`. */
export function useContextMenu(items: () => MenuEntry[], label?: string) {
  const [point, setPoint] = useState<Anchor | null>(null);
  const targetRef = useRef<HTMLElement | null>(null);
  const close = useRef(() => setPoint(null)).current;
  return {
    onContextMenu: (event: MouseEvent) => {
      event.preventDefault();
      targetRef.current = event.currentTarget instanceof HTMLElement ? event.currentTarget : null;
      setPoint({ left: event.clientX, right: event.clientX, top: event.clientY, bottom: event.clientY });
    },
    menu: point
      ? <MenuPopover anchor={point} anchorRef={targetRef} items={items()} onClose={close} label={label} align="start" />
      : null,
  };
}

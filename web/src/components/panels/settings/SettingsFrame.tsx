import { Icon } from "../../ui/Icon";
import { isImeComposing } from "../../ui/keyboard";
import { useEffect, useEffectEvent, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { useT } from "../../../i18n";
import { PanelNotice, type Notice } from "../shared";
import type { SectionId } from "./entries";

const FOCUSABLE = [
  "button:not(:disabled)", "input:not(:disabled)", "select:not(:disabled)", "textarea:not(:disabled)", "a[href]", "summary",
].join(", ");

export function SettingsFrame({
  shown, section, title, notice, search, searching, help, control, navigation, onEscape, onClose, children,
}: {
  shown: boolean;
  section: SectionId;
  title: string;
  notice: Notice;
  search: ReactNode;
  searching: boolean;
  /** The way to an explanation, right after the title. */
  help?: ReactNode;
  /** The switch of the whole page, at the end of the title's line. */
  control?: ReactNode;
  navigation: ReactNode;
  onEscape?: () => void;
  onClose?: () => void;
  children: ReactNode;
}) {
  const tr = useT();
  const frame = useRef<HTMLDivElement>(null);
  const [entered, setEntered] = useState(false);
  useEffect(() => {
    const animation = requestAnimationFrame(() => setEntered(true));
    const selector = window.innerWidth <= 720 ? '.set-tab[aria-selected="true"]' : '.set-search input';
    frame.current?.querySelector<HTMLElement>(selector)?.focus({ preventScroll: true });
    return () => cancelAnimationFrame(animation);
  }, []);
  useEffect(() => {
    frame.current?.querySelector(".set-tab.on")?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [section]);
  // Saving a key removes the field that had the focus, which leaves it on the page; Escape still closes the window.
  const strayEscape = useEffectEvent((event: globalThis.KeyboardEvent) => {
    if (isImeComposing(event) || event.key !== "Escape" || event.defaultPrevented || document.activeElement !== document.body) return;
    event.preventDefault();
    onEscape?.();
  });
  useEffect(() => {
    if (!shown) return undefined;
    const listen = (event: globalThis.KeyboardEvent) => strayEscape(event);
    document.addEventListener("keydown", listen);
    return () => document.removeEventListener("keydown", listen);
  }, [shown]);
  const keys = (event: KeyboardEvent<HTMLDivElement>) => {
    if (isImeComposing(event)) return;
    if (event.key === "Escape" && !event.defaultPrevented && onEscape) {
      event.preventDefault();
      event.stopPropagation();
      onEscape();
    }
    if (event.key !== "Tab" || event.defaultPrevented || !frame.current?.contains(event.target as Node)) return;
    const controls = Array.from(frame.current.querySelectorAll<HTMLElement>(FOCUSABLE))
      .filter((node) => node.tabIndex >= 0 && node.getClientRects().length > 0);
    const first = controls[0];
    const last = controls.at(-1);
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
    if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
  };
  const dismiss = (mobile: boolean) => onClose && <button type="button"
    className={`icon-button settings-close${mobile ? " set-x-m" : ""}`}
    aria-label={tr("web.settings.close")} title={tr(mobile ? "web.settings.close" : "web.settings.close_esc")}
    onClick={onClose}>
    <Icon name="x" size={16} />
  </button>;
  return <div className={`overlay set-ov${shown && entered ? " show" : ""}`} inert={!shown}
    onMouseDown={(event) => { if (event.target === event.currentTarget) onClose?.(); }}>
    <div ref={frame} className={`settings-layout settings${searching ? " searching" : ""}`}
      role="dialog" aria-modal="true" aria-labelledby="settings-title" onKeyDown={keys}>
      <nav className="settings-nav set-nav" aria-label={tr("web.settings.sections")}>
        <div className="set-nav-top"><h1 id="settings-title">{tr("web.settings")}</h1><Saved notice={notice} />{dismiss(true)}</div>
        {search}
        {searching && <div className="set-search-mobile-count" role="status">{title}</div>}
        {navigation}
        <div className="set-nav-foot">
          <Icon name="check" strokeWidth={2.2} size={13} />{tr("web.settings.autosave")}
        </div>
      </nav>
      <div className="set-main">
        <header className="set-head"><h2>{title}</h2>{help}<Saved notice={notice} /><span className="spacer" />{control && <div className="set-page-control">{control}</div>}{dismiss(false)}</header>
        {notice.tone === "error" && <div className="runtime-notice"><PanelNotice notice={notice} /></div>}
        {children}
      </div>
    </div>
  </div>;
}

export function Saved({ notice }: { notice: Notice }) {
  const visible = notice.tone === "ok" || notice.tone === "busy";
  return <span className={`set-saved${visible ? " show" : ""}`} role="status">
    {notice.tone === "ok" && <Icon name="check" strokeWidth={2.2} size={13} />}
    {visible && notice.text}
  </span>;
}

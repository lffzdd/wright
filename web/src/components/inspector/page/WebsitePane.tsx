import { ArrowClockwise, ArrowLeft, ArrowRight, X } from "@phosphor-icons/react";
import { createElement, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { useT } from "../../../i18n";
import { Icon } from "../../ui/Icon";
import { isImeComposing } from "../../ui/keyboard";
import { localPageUrl } from "../localPage";
import { setVisit, websiteUrl } from "./website";

/** The parts of Electron's `<webview>` that are used here. */
type Webview = HTMLElement & {
  loadURL: (url: string) => Promise<void>;
  getURL: () => string;
  getTitle: () => string;
  canGoBack: () => boolean;
  canGoForward: () => boolean;
  goBack: () => void;
  goForward: () => void;
  reload: () => void;
  stop: () => void;
};
type FailedLoad = Event & { errorCode: number; errorDescription: string; isMainFrame: boolean };
type Site = { url: string; loading: boolean; back: boolean; forward: boolean; failure: string };

/** Loading was given up for another page, which is no failure. */
const ABORTED = -3;
const shortUrl = (url: string) => url.replace(/^https:\/\//, "").replace(/\/$/, "");

function useWebsite(opened: string) {
  const view = useRef<Webview>(null);
  const [site, setSite] = useState<Site>({ url: opened, loading: true, back: false, forward: false, failure: "" });
  useEffect(() => {
    const page = view.current;
    if (!page) return;
    const change = (patch: Partial<Site>) => setSite((now) => ({ ...now, ...patch }));
    const moved = () => {
      const url = page.getURL();
      setVisit(opened, { title: page.getTitle(), url });
      change({ url, back: page.canGoBack(), forward: page.canGoForward() });
    };
    const failed = (event: Event) => {
      const { errorCode, errorDescription, isMainFrame } = event as FailedLoad;
      if (isMainFrame && errorCode !== ABORTED) change({ failure: errorDescription || String(errorCode) });
    };
    const heard: [string, (event: Event) => void][] = [
      ["did-start-loading", () => change({ loading: true, failure: "" })],
      ["did-stop-loading", () => change({ loading: false })],
      ["did-navigate", moved], ["did-navigate-in-page", moved], ["page-title-updated", moved],
      ["did-fail-load", failed],
      ["render-process-gone", () => change({ loading: false, failure: "ERR_CRASHED" })],
    ];
    for (const [name, hear] of heard) page.addEventListener(name, hear);
    return () => { for (const [name, hear] of heard) page.removeEventListener(name, hear); };
  }, [opened]);
  // A load that fails also says so in an event.
  const visit = (url: string) => { view.current?.loadURL(url).catch(() => undefined); };
  return { view, site, visit };
}

/** A website in the panel of the desktop app. Its sign-ins and cookies are kept apart from Wright's own page. */
export function WebsitePane({ opened, onOpen }: { opened: string; onOpen: (url: string) => void }) {
  const tr = useT();
  const { view, site, visit } = useWebsite(opened);
  const [text, setText] = useState(shortUrl(opened));
  const [wrong, setWrong] = useState(false);
  useEffect(() => { setText(shortUrl(site.url)); setWrong(false); }, [site.url]);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const local = localPageUrl(text);
    const next = websiteUrl(text);
    setWrong(!local && !next);
    if (local) onOpen(local);
    else if (next) visit(next);
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (isImeComposing(event.nativeEvent) || event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    setText(shortUrl(site.url));
    event.currentTarget.blur();
  };
  const button = (name: string, icon: React.ReactNode, run: () => void, disabled = false) => (
    <button type="button" className="icon-button" aria-label={name} title={name} disabled={disabled} onClick={run}>
      {icon}</button>);
  const outside = tr("web.page.outside");
  return <>
    <form className="page-bar" onSubmit={submit}>
      {button(tr("web.page.back"), <ArrowLeft size={15} />, () => view.current?.goBack(), !site.back)}
      {button(tr("web.page.forward"), <ArrowRight size={15} />, () => view.current?.goForward(), !site.forward)}
      {site.loading
        ? button(tr("web.page.stop"), <X size={15} />, () => view.current?.stop())
        : button(tr("web.page.reload"), <ArrowClockwise size={15} />, () => view.current?.reload())}
      <input className="mono" value={text} aria-label={tr("web.page.website")} aria-invalid={wrong} spellCheck={false}
        autoCapitalize="off" onFocus={(event) => event.currentTarget.select()}
        onChange={(event) => { setText(event.target.value); setWrong(false); }} onKeyDown={onKeyDown} />
      <a className="icon-button" href={site.url} target="_blank" rel="noreferrer" data-outside
        aria-label={outside} title={outside}><Icon name="external" size={15} /></a>
    </form>
    {wrong && <p className="form-error page-note" role="alert">{tr("web.page.no_address")}</p>}
    {site.failure && <p className="hint page-note" role="alert">
      {tr("web.page.failed", { address: shortUrl(site.url), reason: site.failure })}</p>}
    <div className="page-view" hidden={Boolean(site.failure)}>
      {createElement("webview", {
        ref: view, className: "page-frame", src: opened, partition: "persist:browser", allowpopups: "true",
      })}
    </div>
  </>;
}

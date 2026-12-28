import { ArrowClockwise, CursorClick } from "@phosphor-icons/react";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type RefObject } from "react";
import { api } from "../../api";
import { formatShortcut } from "../../app/shortcuts";
import { useT } from "../../i18n";
import { Icon } from "../ui/Icon";
import { isImeComposing } from "../ui/keyboard";
import { localPageUrl, shortPageUrl } from "./localPage";
import { MarkCard } from "./page/MarkCard";
import { PICK_SHORTCUT, usePagePicker } from "./page/usePagePicker";
import { showsWebsites, websiteUrl } from "./page/website";
import { WebsitePane } from "./page/WebsitePane";

/** How often a server that does not answer yet is asked again. */
const RETRY_MS = 1500;
type PageState = "checking" | "ok" | "unreachable" | "refused";
/** `frame` is the address at which the console's own server passes the page on. */
type Page = { state: PageState; frame?: string | null };
const CHECKING: Page = { state: "checking" };

/** Tracks whether the browser tab itself is visible, so background tabs do not keep polling localhost. */
function useDocumentVisible() {
  const [visible, setVisible] = useState(() => typeof document === "undefined" || !document.hidden);
  useEffect(() => {
    const sync = () => setVisible(!document.hidden);
    document.addEventListener("visibilitychange", sync);
    return () => document.removeEventListener("visibilitychange", sync);
  }, []);
  return visible;
}

/** Asks the console's server whether the page can be shown; a frame that stays empty does not tell. */
function usePageState(url: string, attempt: number, shown: boolean) {
  const [page, setPage] = useState<Page>(CHECKING);
  const { state } = page;
  const visible = useDocumentVisible();
  useEffect(() => { setPage(CHECKING); }, [url, attempt]);
  const waiting = shown && visible && url !== "" && (state === "checking" || state === "unreachable");
  useEffect(() => {
    if (!waiting) return;
    let current = true;
    let timer = 0;
    const ask = () => {
      api.localPage(url).catch((): Page => ({ state: "unreachable" })).then((next) => {
        if (!current) return;
        setPage(next);
        // A server that is still starting shows up by itself.
        if (next.state === "unreachable") timer = window.setTimeout(ask, RETRY_MS);
      });
    };
    ask();
    return () => { current = false; window.clearTimeout(timer); };
  }, [waiting, url, attempt]);
  return page;
}

function PageBody({ url, page, attempt, frame }: {
  url: string; page: Page; attempt: number; frame: RefObject<HTMLIFrameElement | null>;
}) {
  const tr = useT();
  const address = shortPageUrl(url);
  const { state } = page;
  if (state === "checking") return <p className="hint page-note" role="status">{tr("web.page.loading")}</p>;
  if (state === "unreachable") {
    return <p className="hint page-note page-retrying" role="status">
      <span className="page-spin" aria-hidden="true" />
      <span>{tr("web.page.unreachable", { address })}</span>
    </p>;
  }
  if (state === "refused") return <div className="page-note">
    <p className="hint">{tr("web.page.refused", { address })}</p>
    <a className="button" href={url} target="_blank" rel="noreferrer" data-outside>{tr("web.page.outside")}</a>
  </div>;
  // Without allow-top-navigation the page cannot take the console's place.
  return <iframe ref={frame} key={attempt} className="page-frame" src={page.frame ?? url} title={address} referrerPolicy="no-referrer"
    sandbox="allow-scripts allow-same-origin allow-forms allow-modals allow-popups allow-popups-to-escape-sandbox allow-downloads" />;
}

type PageProps = { url: string; shown: boolean; ports: number[]; onOpen: (url: string) => void; takesFocus?: boolean };

/** A page beside the conversation: one of this machine, and in the desktop app also a website. */
export function PagePane(props: PageProps) {
  if (showsWebsites() && websiteUrl(props.url)) return <WebsitePane opened={props.url} onOpen={props.onOpen} />;
  return <LocalPagePane {...props} />;
}

/** A page served on this machine. `ports` are the ones the session's commands listen on. */
function LocalPagePane({ url, shown, ports, onOpen, takesFocus = true }: PageProps) {
  const tr = useT();
  const websites = showsWebsites();
  const inputRef = useRef<HTMLInputElement>(null);
  const [text, setText] = useState(shortPageUrl(url));
  const [wrong, setWrong] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const page = usePageState(url, attempt, shown);
  const frame = useRef<HTMLIFrameElement>(null);
  const picker = usePagePicker(frame, shown, onOpen);
  const canPick = picker.ready && page.state === "ok";
  useEffect(() => { setText(shortPageUrl(url)); setWrong(false); }, [url]);
  useEffect(() => { if (!url && shown && takesFocus) inputRef.current?.focus(); }, [url, shown, takesFocus]);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!text.trim()) { setWrong(false); return; }
    const next = localPageUrl(text) ?? (websites ? websiteUrl(text) : null);
    setWrong(!next);
    if (!next) return;
    if (next === url) setAttempt((value) => value + 1);
    else onOpen(next);
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (isImeComposing(event.nativeEvent)) {
      if (event.key === "Enter") event.preventDefault();
      return;
    }
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      setText(shortPageUrl(url));
      setWrong(false);
      event.currentTarget.blur();
    }
  };
  const uniquePorts = [...new Set(ports)];
  const outside = tr("web.page.outside");
  const reload = tr("web.page.reload");
  const pick = tr("web.page.pick");
  return <>
    <form className="page-bar" onSubmit={submit}>
      <input ref={inputRef} className="mono" value={text} aria-label={tr("web.page.address")} aria-invalid={wrong}
        placeholder="localhost:3000" spellCheck={false} autoCapitalize="off"
        onChange={(event) => { setText(event.target.value); setWrong(false); }} onKeyDown={onKeyDown} />
      {url && <>
        <button type="button" className="icon-button page-pick" aria-label={pick} aria-pressed={picker.on}
          title={`${pick} ${formatShortcut(PICK_SHORTCUT)}`} disabled={!canPick} onClick={() => picker.toggle()}>
          <CursorClick size={16} weight={picker.on ? "fill" : "regular"} /></button>
        <button type="button" className="icon-button" aria-label={reload} title={reload}
          onClick={() => setAttempt((value) => value + 1)}><ArrowClockwise size={15} /></button>
        <a className="icon-button" href={url} target="_blank" rel="noreferrer" data-outside
          aria-label={outside} title={outside}><Icon name="external" size={15} /></a>
      </>}
    </form>
    {wrong && <p className="form-error page-note" role="alert">{tr(websites ? "web.page.no_address" : "web.page.not_local")}</p>}
    {url
      ? <div className="page-view">
        <PageBody url={url} page={page} attempt={attempt} frame={frame} />
        {canPick && picker.on && !picker.selection && <p className="page-pick-hint" role="status">
          {tr("web.page.pick_hint")}</p>}
        {canPick && picker.on && picker.selection && <MarkCard picked={picker.selection.picked}
          box={picker.selection.box} saving={picker.saving} onCancel={picker.drop}
          onSave={(note, send) => { void picker.save(note, send); }} />}
      </div>
      : <div className="page-note">
        <p className="hint">{tr(websites ? "web.page.intro_desktop" : "web.page.intro")}</p>
        {uniquePorts.map((port) => <button key={port} type="button" className="button"
          onClick={() => onOpen(`http://localhost:${port}/`)}>{`localhost:${port}`}</button>)}
      </div>}
  </>;
}

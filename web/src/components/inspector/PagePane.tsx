import { ArrowClockwise } from "@phosphor-icons/react";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import { Icon } from "../ui/Icon";
import { isImeComposing } from "../ui/keyboard";
import { localPageUrl, shortPageUrl } from "./localPage";

/** How often a server that does not answer yet is asked again. */
const RETRY_MS = 1500;
type PageState = "checking" | "ok" | "unreachable" | "refused";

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
  const [state, setState] = useState<PageState>("checking");
  const visible = useDocumentVisible();
  useEffect(() => { setState("checking"); }, [url, attempt]);
  const waiting = shown && visible && url !== "" && (state === "checking" || state === "unreachable");
  useEffect(() => {
    if (!waiting) return;
    let current = true;
    let timer = 0;
    const ask = () => {
      api.localPage(url).then((result) => result.state, () => "unreachable" as const).then((next) => {
        if (!current) return;
        setState(next);
        // A server that is still starting shows up by itself.
        if (next === "unreachable") timer = window.setTimeout(ask, RETRY_MS);
      });
    };
    ask();
    return () => { current = false; window.clearTimeout(timer); };
  }, [waiting, url, attempt]);
  return state;
}

function PageBody({ url, state, attempt }: { url: string; state: PageState; attempt: number }) {
  const tr = useT();
  const address = shortPageUrl(url);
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
  return <iframe key={attempt} className="page-frame" src={url} title={address} referrerPolicy="no-referrer"
    sandbox="allow-scripts allow-same-origin allow-forms allow-modals allow-popups allow-popups-to-escape-sandbox allow-downloads" />;
}

/** A page served on this machine, beside the conversation. `ports` are the ones the session's commands listen on. */
export function PagePane({ url, shown, ports, onOpen, takesFocus = true }: {
  url: string; shown: boolean; ports: number[]; onOpen: (url: string) => void; takesFocus?: boolean;
}) {
  const tr = useT();
  const inputRef = useRef<HTMLInputElement>(null);
  const [text, setText] = useState(shortPageUrl(url));
  const [wrong, setWrong] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const state = usePageState(url, attempt, shown);
  useEffect(() => { setText(shortPageUrl(url)); setWrong(false); }, [url]);
  useEffect(() => { if (!url && shown && takesFocus) inputRef.current?.focus(); }, [url, shown, takesFocus]);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!text.trim()) { setWrong(false); return; }
    const next = localPageUrl(text);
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
  return <>
    <form className="page-bar" onSubmit={submit}>
      <input ref={inputRef} className="mono" value={text} aria-label={tr("web.page.address")} aria-invalid={wrong}
        placeholder="localhost:3000" spellCheck={false} autoCapitalize="off"
        onChange={(event) => { setText(event.target.value); setWrong(false); }} onKeyDown={onKeyDown} />
      {url && <>
        <button type="button" className="icon-button" aria-label={reload} title={reload}
          onClick={() => setAttempt((value) => value + 1)}><ArrowClockwise size={15} /></button>
        <a className="icon-button" href={url} target="_blank" rel="noreferrer" data-outside
          aria-label={outside} title={outside}><Icon name="external" size={15} /></a>
      </>}
    </form>
    {wrong && <p className="form-error page-note" role="alert">{tr("web.page.not_local")}</p>}
    {url
      ? <PageBody url={url} state={state} attempt={attempt} />
      : <div className="page-note">
        <p className="hint">{tr("web.page.intro")}</p>
        {uniquePorts.map((port) => <button key={port} type="button" className="button"
          onClick={() => onOpen(`http://localhost:${port}/`)}>{`localhost:${port}`}</button>)}
      </div>}
  </>;
}

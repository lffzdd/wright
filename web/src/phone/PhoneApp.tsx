import { useEffect, useState, useSyncExternalStore, type ComponentType } from "react";
import { DialogHost } from "../components/ui/dialogs";
import { ImageLightbox } from "../components/ui/ImageLightbox";
import { useT } from "../i18n";
import { setTransport } from "../transport";
import { AboutPhone } from "./AboutPhone";
import { Gate } from "./Gate";
import type { Access, Link } from "./link";
import { withOwnPreferences } from "./preferences";
import { startWorker } from "./worker";

const BANNER_AFTER_MS = 2000;

/** Files of the computer are opened here: another tab would ask the relay, which does not have them. */
function useFileLinks(link: Link) {
  const [picture, setPicture] = useState<{ src: string; filename: string } | null>(null);
  useEffect(() => {
    const open = async (path: string, name: string) => {
      const response = await link.request(path);
      if (!response.ok) return;
      const file = await response.blob();
      const src = URL.createObjectURL(file);
      if (file.type.startsWith("image/")) {
        setPicture({ src, filename: name });
        return;
      }
      Object.assign(document.createElement("a"), { href: src, download: name }).click();
      window.setTimeout(() => URL.revokeObjectURL(src), 60_000);
    };
    const clicked = (event: MouseEvent) => {
      const anchor = event.target instanceof Element ? event.target.closest("a") : null;
      if (event.defaultPrevented || !anchor || anchor.origin !== location.origin) return;
      if (!anchor.pathname.startsWith("/api/v1/")) return;
      event.preventDefault();
      const name = anchor.download || anchor.title || anchor.pathname.split("/").pop()!;
      open(anchor.pathname + anchor.search, name).catch(() => undefined);
    };
    document.addEventListener("click", clicked);
    return () => document.removeEventListener("click", clicked);
  }, [link]);
  const close = () => {
    if (picture) URL.revokeObjectURL(picture.src);
    setPicture(null);
  };
  return picture && <ImageLightbox images={[picture]} index={0} onIndex={() => undefined} onClose={close} />;
}

/** Says that the line was cut, unless it is back at once. */
function LostBanner({ link }: { link: Link }) {
  const tr = useT();
  const state = useSyncExternalStore(link.watch, () => link.state);
  const [shown, setShown] = useState(false);
  const cut = state !== "connected";
  useEffect(() => {
    if (!cut) { setShown(false); return; }
    const timer = window.setTimeout(() => setShown(true), BANNER_AFTER_MS);
    return () => window.clearTimeout(timer);
  }, [cut]);
  if (!shown) return null;
  return <div className="phone-banner" role="status">
    <span>{tr(state === "away" ? "web.phone.away" : "web.phone.lost")}</span>
    <button type="button" className="text-button" onClick={link.wake}>{tr("web.retry")}</button>
  </div>;
}

/** The conversations of the computer, once the way to it is there. */
export function PhoneApp({ link, access, forget }: { link: Link; access: Access; forget: () => Promise<void> }) {
  const state = useSyncExternalStore(link.watch, () => link.state);
  const [App, setApp] = useState<ComponentType | null>(null);
  const [about, setAbout] = useState(false);
  const picture = useFileLinks(link);
  const connected = state === "connected";
  useEffect(() => {
    if (!connected) return;
    let current = true;
    setTransport({
      request: withOwnPreferences(link.request), open: link.open, aboutPhone: () => setAbout(true),
    });
    Promise.all([import("../App"), startWorker(link).catch(() => undefined)])
      .then(([part]) => { if (current) setApp((known: ComponentType | null) => known ?? part.default); })
      .catch(() => undefined);
    return () => { current = false; };
  }, [connected, link]);

  if (state === "refused" || state === "stale" || !App) return <><Gate state={state} retry={link.wake} /><DialogHost /></>;
  const leave = () => {
    link.tell({ leave: true });
    void forget();
    setAbout(false);
  };
  return <>
    <App />
    <LostBanner link={link} />
    {picture}
    {about && <AboutPhone link={link} access={access} close={() => setAbout(false)} leave={leave} />}
  </>;
}

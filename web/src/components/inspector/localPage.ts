import { useEffect } from "react";

const LOCAL = /^(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1?\])$/;

/**
 * The address of a page on this machine, from what a person types ("5173", "localhost:3000/login") or a link.
 * Null for anywhere else: only these can be shown in the panel.
 */
export function localPageUrl(text: string): string | null {
  const typed = text.trim();
  if (!typed) return null;
  const address = /^:?\d+(\/|$)/.test(typed) ? `localhost:${typed.replace(/^:/, "")}` : typed;
  try {
    const url = new URL(/^[a-z][a-z\d+.-]*:\/\//i.test(address) ? address : `http://${address}`);
    if (!/^https?:$/.test(url.protocol) || !LOCAL.test(url.hostname)) return null;
    // Where a server listens is not where a browser goes; and a policy cannot name an IPv6 address.
    if (url.hostname !== "127.0.0.1") url.hostname = "localhost";
    url.username = "";
    url.password = "";
    return url.href;
  } catch { return null; }
}

/** The address as a tab and the field show it: "localhost:5173/login". */
export const shortPageUrl = (url: string) => url.replace(/^http:\/\//, "").replace(/\/$/, "");

/** A plain click on a link to a page of this machine opens it in the panel; with ⌘ or Ctrl it opens as usual. */
export function useLocalPageLinks(open: ((url: string) => void) | null) {
  useEffect(() => {
    if (!open) return;
    const follow = (event: MouseEvent) => {
      const elsewhere = event.metaKey || event.ctrlKey || event.shiftKey || event.altKey;
      if (event.defaultPrevented || event.button || elsewhere) return;
      const link = (event.target as Element | null)?.closest?.<HTMLAnchorElement>("a[href][target=_blank]");
      if (!link || link.hasAttribute("data-outside") || link.origin === window.location.origin) return;
      const url = localPageUrl(link.href);
      if (!url) return;
      event.preventDefault();
      open(url);
    };
    document.addEventListener("click", follow);
    return () => document.removeEventListener("click", follow);
  }, [open]);
}

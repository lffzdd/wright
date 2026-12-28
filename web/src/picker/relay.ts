/**
 * The page is served from another address than its own, so other servers of this machine would refuse what it asks.
 * Their addresses are changed to ones the console's proxy passes on, after it asked them as a browser does
 * (src/wright/interfaces/web/page_proxy.py).
 */
const LOCAL = /^(localhost|127\.0\.0\.1)$/;

export type Relay = (url: string | URL, cookies: boolean) => string | null;

/** Where to ask instead; null for an address that needs no help. `page` is the page's own origin. */
export function relayFor(page: string, here: URL): Relay {
  const own = new URL(page);
  return (asked, cookies) => {
    let url: URL;
    try { url = new URL(asked, document.baseURI); } catch { return null; }
    const scheme = url.protocol.replace(/^ws/, "http");
    if (!/^https?:$/.test(scheme) || !LOCAL.test(url.hostname) || url.host === here.host) return null;
    const rest = `${url.pathname}${url.search}`;
    if (url.host === own.host && scheme === own.protocol) return rest;
    const port = url.port || (scheme === "https:" ? "443" : "80");
    return `/__wright/${cookies ? "with" : "without"}/${scheme.slice(0, -1)}/${url.hostname}:${port}${rest}`;
  };
}

type Opened = { method: string; url: string | URL; rest: [boolean, string?, string?]; headers: [string, string][] };

function relayOldRequests(relay: Relay) {
  const { open, send, setRequestHeader } = XMLHttpRequest.prototype;
  const waiting = new WeakMap<XMLHttpRequest, Opened>();
  Object.assign(XMLHttpRequest.prototype, {
    open(this: XMLHttpRequest, method: string, url: string | URL, async = true, user?: string, password?: string) {
      const next = relay(url, false);
      if (next === null) waiting.delete(this);
      else waiting.set(this, { method, url, rest: [async, user, password], headers: [] });
      open.call(this, method, next ?? url, async, user, password);
    },
    setRequestHeader(this: XMLHttpRequest, name: string, value: string) {
      setRequestHeader.call(this, name, value);
      waiting.get(this)?.headers.push([name, value]);
    },
    send(this: XMLHttpRequest, body?: XMLHttpRequestBodyInit | Document | null) {
      const opened = waiting.get(this);
      if (opened && this.withCredentials) {
        // Whether cookies go along is known only now. Opened again, it has lost its headers.
        open.call(this, opened.method, relay(opened.url, true) ?? opened.url, ...opened.rest);
        for (const [name, value] of opened.headers) setRequestHeader.call(this, name, value);
      }
      send.call(this, body);
    },
  });
}

export function relayRequests(relay: Relay) {
  const { fetch: plainFetch, WebSocket: PlainSocket, EventSource: PlainEvents } = window;
  window.fetch = (input, init) => {
    const asked = input instanceof Request ? input.url : input;
    if ((init?.mode ?? (input instanceof Request ? input.mode : "")) === "no-cors") return plainFetch.call(window, input, init);
    const cookies = (init?.credentials ?? (input instanceof Request ? input.credentials : "same-origin")) === "include";
    const next = relay(asked, cookies);
    if (next === null) return plainFetch.call(window, input, init);
    // What the server must allow is decided there; to the browser this is a request to the page's own server.
    const mode = { mode: "same-origin", credentials: "same-origin" } as const;
    return plainFetch.call(window, input instanceof Request ? new Request(next, input) : next, { ...init, ...mode });
  };
  relayOldRequests(relay);
  const socketUrl = (url: string | URL) => {
    const next = relay(url, true);
    return next === null ? url : new URL(next, location.origin.replace(/^http/, "ws"));
  };
  window.WebSocket = class extends PlainSocket {
    constructor(url: string | URL, protocols?: string | string[]) { super(socketUrl(url), protocols); }
  };
  window.EventSource = class extends PlainEvents {
    constructor(url: string | URL, init?: EventSourceInit) {
      super(relay(url, Boolean(init?.withCredentials)) ?? url, init);
    }
  };
}

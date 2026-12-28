/** How the page reaches Wright: its own server, or from a phone the encrypted link to the computer. */

/** What the page uses of a `WebSocket`. */
export type Socket = {
  readyState: number;
  onopen: ((event: Event) => void) | null;
  onmessage: ((message: MessageEvent) => void) | null;
  onclose: ((event: CloseEvent) => void) | null;
  send: (data: string) => void;
  close: () => void;
};

export type Transport = {
  request: (path: string, init?: RequestInit) => Promise<Response>;
  open: (path: string) => Socket;
  /** On a phone: shows the page about this phone. What changes the computer is not offered there. */
  aboutPhone?: () => void;
};

const direct: Transport = {
  request: (path, init) => fetch(path, init),
  open: (path) => new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}${path}`),
};

let current = direct;

/** To be called before the page is first drawn. */
export function setTransport(next: Transport | null): void {
  current = next ?? direct;
}

export function transport(): Transport {
  return current;
}

export function onPhone(): boolean {
  return current.aboutPhone !== undefined;
}

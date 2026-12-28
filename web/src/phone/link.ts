import type { Socket } from "../transport";
import { CHUNK, decode, encode, frame, KIND, parse, type Kind } from "./frames";
import { type Cipher, Initiator, joined } from "./noise";

/** The computer this phone is paired with, and the phone's own key. */
export type Access = { channel: string; computer: Uint8Array<ArrayBuffer>; key: CryptoKeyPair };
export type Computer = { computer: string; version: string; push_key: string };
/** `away`: the computer is not at the relay. `refused`: not paired. `stale`: the code was used or is old. */
export type LinkState = "connecting" | "connected" | "away" | "lost" | "refused" | "stale";

type Bytes = Uint8Array<ArrayBuffer>;
type Stream = { take: (kind: number, body: Bytes) => void; lost: () => void };
type Control = { paired?: string; pong?: number; push?: boolean; move?: string };

const PROTOCOL = "wright-remote/1 ";
const RETRY_MS = [300, 1000, 2000, 5000];
const ANSWER_MS = 20_000;
const PONG_MS = 6000;
const PING_EVERY_MS = 25_000;
const AWAY = 4404;
const REMOVED = 4403;
const NO_BODY = new Set([101, 204, 205, 304]);

class Refused extends Error {
  constructor(readonly reason: string) { super(reason); }
}

const connectionLost = () => new TypeError("The connection to the computer was lost");

/** The encrypted line to the computer. It comes back by itself; what was under way is told that it was cut. */
export class Link {
  state: LinkState = "connecting";
  computer: Computer | null = null;
  private line: WebSocket | null = null;
  private send: Cipher | null = null;
  private sending: Promise<void> = Promise.resolve();
  private streams = new Map<number, Stream>();
  private waiting = new Set<() => void>();
  private answers = new Set<(message: Control) => void>();
  private number = 0;
  private failures = 0;
  private retry: number | undefined;
  private pinging: number | undefined;
  private watchers = new Set<() => void>();
  private closed = false;

  /** `invitation` is the secret of the code that was scanned; `paired` is told when the computer took this phone in. */
  constructor(private readonly access: Access, private invitation: string, private readonly paired: () => void) {}

  start(): void {
    document.addEventListener("visibilitychange", this.shown);
    window.addEventListener("online", this.wake);
    this.pinging = window.setInterval(() => { if (!document.hidden) this.check(); }, PING_EVERY_MS);
    void this.connect();
  }

  stop(): void {
    this.closed = true;
    document.removeEventListener("visibilitychange", this.shown);
    window.removeEventListener("online", this.wake);
    window.clearInterval(this.pinging);
    window.clearTimeout(this.retry);
    this.line?.close();
  }

  watch = (changed: () => void): (() => void) => {
    this.watchers.add(changed);
    return () => { this.watchers.delete(changed); };
  };

  /** Try now instead of at the next turn. */
  wake = (): void => {
    if (this.closed || this.line || this.state === "refused" || this.state === "stale") return;
    this.failures = 0;
    window.clearTimeout(this.retry);
    void this.connect();
  };

  private shown = (): void => {
    if (this.state === "connected") {
      this.say(KIND.control, 0, encode({ visible: !document.hidden }));
      // A phone that slept often has a line that only looks alive.
      if (!document.hidden) this.check();
    } else if (!document.hidden) this.wake();
  };

  private check(): void {
    const line = this.line;
    if (!line || this.state !== "connected") return;
    this.ask({ ping: 1 }, (message) => message.pong !== undefined, PONG_MS).catch(() => {
      if (this.line === line) this.drop(line, 1006);
    });
  }

  private setState(next: LinkState): void {
    if (this.state === next) return;
    this.state = next;
    for (const changed of [...this.watchers]) changed();
  }

  private async connect(): Promise<void> {
    if (this.closed || this.line) return;
    const base = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}`;
    const line = new WebSocket(`${base}/relay/phone/${this.access.channel}`);
    line.binaryType = "arraybuffer";
    this.line = line;
    let shake: Initiator | null = null;
    let receive: Cipher | null = null;
    let taking: Promise<void> = Promise.resolve();
    const take = async (data: ArrayBuffer): Promise<void> => {
      if (this.line !== line) return;
      const message = new Uint8Array(data);
      if (receive) {
        this.hear(parse(await receive.open(message)));
        return;
      }
      if (!shake) return;
      const { payload, send, receive: opened } = await shake.finish(message);
      const answer = decode<Computer & { refused?: string }>(payload);
      if (answer.refused) throw new Refused(answer.refused);
      receive = opened;
      this.computer = answer;
      this.send = send;
      this.say(KIND.control, 0, encode({ visible: !document.hidden }));
    };
    line.onopen = () => {
      const prologue = new Uint8Array(new TextEncoder().encode(PROTOCOL + this.access.channel));
      Initiator.start(this.access.key, this.access.computer, prologue).then(async (started) => {
        shake = started;
        line.send(await started.hello(encode({ name: phoneName(), invitation: this.invitation })));
      }).catch(() => this.drop(line, 1006));
    };
    // Opening takes time, and the messages have to stay in order.
    line.onmessage = (event: MessageEvent<ArrayBuffer>) => {
      taking = taking.then(() => take(event.data)).catch((error) => {
        this.drop(line, error instanceof Refused ? REMOVED : 1006, error instanceof Refused ? error.reason : "");
      });
    };
    line.onclose = (event) => { void taking.then(() => this.drop(line, event.code)); };
  }

  private drop(line: WebSocket, code: number, reason = ""): void {
    if (this.line !== line) return;
    this.line = null;
    this.send = null;
    line.close();
    const cut = [...this.streams.values()];
    this.streams.clear();
    for (const stream of cut) stream.lost();
    if (this.closed) return;
    if (code === REMOVED) {
      this.setState(reason === "expired" ? "stale" : "refused");
      for (const go of [...this.waiting]) go();
      return;
    }
    this.setState(code === AWAY ? "away" : "lost");
    const wait = RETRY_MS[Math.min(this.failures, RETRY_MS.length - 1)];
    this.failures += 1;
    // A page nobody looks at tries again when it is shown.
    if (!document.hidden) this.retry = window.setTimeout(() => { void this.connect(); }, wait);
  }

  private hear({ kind, stream, body }: ReturnType<typeof parse>): void {
    if (kind !== KIND.control) {
      this.streams.get(stream)?.take(kind, body);
      return;
    }
    const message = decode<Control>(body);
    if (message.paired !== undefined) {
      this.invitation = "";
      this.failures = 0;
      this.paired();
      this.setState("connected");
      for (const go of [...this.waiting]) go();
    }
    for (const answer of [...this.answers]) answer(message);
  }

  private say(kind: Kind, stream: number, body?: Uint8Array): void {
    const { line, send } = this;
    if (!line || !send) return;
    const sealed = send.seal(frame(kind, stream, body));
    this.sending = this.sending.then(async () => {
      const data = await sealed;
      if (line.readyState === WebSocket.OPEN) line.send(data);
    });
  }

  private sayBody(stream: number, content: Uint8Array): void {
    for (let at = 0; at < content.length; at += CHUNK) this.say(KIND.data, stream, content.subarray(at, at + CHUNK));
    this.say(KIND.end, stream);
  }

  /** Asks the computer something about this phone. */
  ask(asked: Record<string, unknown>, isAnswer: (message: Control) => boolean, patience = ANSWER_MS): Promise<Control> {
    return new Promise((resolve, reject) => {
      const done = (message: Control) => {
        if (!isAnswer(message)) return;
        this.answers.delete(done);
        window.clearTimeout(timer);
        resolve(message);
      };
      const timer = window.setTimeout(() => { this.answers.delete(done); reject(connectionLost()); }, patience);
      this.answers.add(done);
      this.say(KIND.control, 0, encode(asked));
    });
  }

  tell(asked: Record<string, unknown>): void {
    this.say(KIND.control, 0, encode(asked));
  }

  private connected(): Promise<void> {
    if (this.state === "connected") return Promise.resolve();
    return new Promise((resolve, reject) => {
      const go = () => {
        this.waiting.delete(go);
        window.clearTimeout(timer);
        if (this.state === "connected") resolve(); else reject(connectionLost());
      };
      const timer = window.setTimeout(go, ANSWER_MS);
      this.waiting.add(go);
    });
  }

  /** Like `fetch`. A question is asked again when the line was cut; what changes something never is. */
  request = async (path: string, init: RequestInit = {}): Promise<Response> => {
    const method = (init.method ?? "GET").toUpperCase();
    const sent = method === "GET" ? null : new Response(init.body ?? null);
    const type = new Headers(init.headers).get("content-type") ?? sent?.headers.get("content-type") ?? "";
    const body = sent && new Uint8Array(await sent.arrayBuffer());
    for (let attempt = 0; ; attempt += 1) {
      await this.connected();
      try {
        return await this.requestOnce({ method, path, type }, body, init.signal ?? null);
      } catch (error) {
        if (method !== "GET" || attempt >= 2 || init.signal?.aborted) throw error;
      }
    }
  };

  private requestOnce(
    asked: { method: string; path: string; type: string }, content: Uint8Array | null, signal: AbortSignal | null,
  ): Promise<Response> {
    const stream = this.number += 1;
    return new Promise((resolve, reject) => {
      const parts: Bytes[] = [];
      let head: { status: number; headers?: Record<string, string> } | null = null;
      const finish = () => { this.streams.delete(stream); signal?.removeEventListener("abort", abort); };
      const abort = () => {
        finish();
        this.say(KIND.close, stream);
        reject(new DOMException("Aborted", "AbortError"));
      };
      const fail = () => { finish(); reject(connectionLost()); };
      this.streams.set(stream, { lost: fail, take: (kind, body) => {
        if (kind === KIND.head) head = decode(body);
        else if (kind === KIND.data) parts.push(body);
        else if (kind === KIND.end && head) {
          finish();
          resolve(new Response(NO_BODY.has(head.status) ? null : joined(...parts), head));
        } else fail();
      } });
      if (signal?.aborted) { abort(); return; }
      signal?.addEventListener("abort", abort);
      this.say(KIND.open, stream, encode(asked));
      if (content) this.sayBody(stream, content);
    });
  }

  /** Like `new WebSocket`, for the events of a session. */
  open = (path: string): Socket => {
    const stream = this.number += 1;
    let parts: Bytes[] = [];
    const socket: Socket = {
      readyState: WebSocket.CONNECTING, onopen: null, onmessage: null, onclose: null,
      send: (data) => this.sayBody(stream, new TextEncoder().encode(data)),
      close: () => {
        if (socket.readyState === WebSocket.CLOSED) return;
        if (this.streams.has(stream)) this.say(KIND.close, stream);
        end(1000);
      },
    };
    const end = (code: number) => {
      if (socket.readyState === WebSocket.CLOSED) return;
      this.streams.delete(stream);
      socket.readyState = WebSocket.CLOSED;
      // As with a real one, never while whoever closes it is still at it.
      queueMicrotask(() => socket.onclose?.(new CloseEvent("close", { code })));
    };
    const take = (kind: number, body: Bytes) => {
      if (kind === KIND.head) {
        socket.readyState = WebSocket.OPEN;
        socket.onopen?.(new Event("open"));
      } else if (kind === KIND.data) parts.push(body);
      else if (kind === KIND.end) {
        const data = new TextDecoder().decode(joined(...parts));
        parts = [];
        socket.onmessage?.(new MessageEvent("message", { data }));
      } else end(decode<{ code: number }>(body).code);
    };
    this.connected().then(() => {
      if (socket.readyState === WebSocket.CLOSED) return;
      this.streams.set(stream, { take, lost: () => end(1006) });
      this.say(KIND.open, stream, encode({ stream: path }));
    }, () => end(1006));
    return socket;
  };
}

/** What the computer lists this phone as. */
export function phoneName(agent = navigator.userAgent): string {
  const device = /iPhone|iPad|Android/.exec(agent)?.[0] ?? "";
  const model = /Android [^;]*; ([^;)]+?)(?: Build\/[^)]*)?\)/.exec(agent)?.[1];
  const browser = /CriOS|EdgiOS|FxiOS|EdgA|Firefox|Chrome|Safari/.exec(agent)?.[0] ?? "";
  const names: Record<string, string> = { CriOS: "Chrome", EdgiOS: "Edge", EdgA: "Edge", FxiOS: "Firefox" };
  const known = model && model !== "K" ? model : device || "Browser";
  return [known, names[browser] ?? browser].filter(Boolean).join(" · ");
}

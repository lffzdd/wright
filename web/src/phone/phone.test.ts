import { afterEach, beforeEach, expect, it, vi } from "vitest";
import vector from "../../../tests/remote/noise_vector.json";
import type { Socket } from "../transport";
import { channelOf, decodeKey, encodeKey, readInvitation } from "./address";
import { decode, encode, frame, KIND, parse } from "./frames";
import { Link, phoneName, type Access } from "./link";
import { Cipher, Initiator, joined, newKey } from "./noise";
import { withOwnPreferences } from "./preferences";

type Bytes = Uint8Array<ArrayBuffer>;
const bytes = (hex: string): Bytes => Uint8Array.from(hex.match(/../g)!, (pair) => parseInt(pair, 16));
const hex = (data: Uint8Array) => [...data].map((byte) => byte.toString(16).padStart(2, "0")).join("");
const text = (value: string): Bytes => new Uint8Array(new TextEncoder().encode(value));
const counted = (from: number): Bytes => Uint8Array.from({ length: 32 }, (_, at) => from + at);

/** A pair from a private key that is known, as only tests have it. */
async function pairOf(secret: Bytes): Promise<CryptoKeyPair> {
  const pkcs8 = joined(bytes("302e020100300506032b656e04220420"), secret);
  const usable = await crypto.subtle.importKey("pkcs8", pkcs8, { name: "X25519" }, true, ["deriveBits"]);
  const { x } = await crypto.subtle.exportKey("jwk", usable);
  const publicKey = await crypto.subtle.importKey("raw", decodeKey(x!), { name: "X25519" }, true, []);
  return { privateKey: usable, publicKey };
}

it("shakes hands as published", async () => {
  const computer = await pairOf(counted(32));
  const other = new Uint8Array(await crypto.subtle.exportKey("raw", computer.publicKey));
  const shake = await Initiator.start(await pairOf(counted(0)), other, text("wright"), await pairOf(counted(64)));
  expect(hex(await shake.hello(text("hi")))).toBe(vector.hello);
  const { payload, send, receive } = await shake.finish(bytes(vector.answer));
  expect(new TextDecoder().decode(payload)).toBe("yes");
  expect(hex(await send.seal(text("one")))).toBe(vector.first);
  expect(new TextDecoder().decode(await receive.open(bytes(vector.back)))).toBe("two");
  await expect(receive.open(bytes(vector.back))).rejects.toThrow();
});

it("reads the address of a code", () => {
  const key = encodeKey(counted(7));
  const channel = "a".repeat(22);
  expect(readInvitation(`https://r.example/c/${channel}/#k=${key}&i=secret`))
    .toEqual({ channel, computer: counted(7), secret: "secret" });
  for (const wrong of ["nonsense", `https://r.example/c/${channel}/`, `https://r.example/c/${channel}/#k=abc&i=x`,
    `https://r.example/c/short/#k=${key}&i=x`]) expect(readInvitation(wrong)).toBeNull();
  expect(channelOf("/")).toBe("");
});

it("names the phone", () => {
  expect(phoneName("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Version/18.0 Mobile/15E148 Safari/604.1"))
    .toBe("iPhone · Safari");
  expect(phoneName("Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 Chrome/140.0 Mobile Safari/537.36"))
    .toBe("Pixel 9 · Chrome");
  expect(phoneName("Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 Chrome/140.0 Mobile Safari/537.36"))
    .toBe("Android · Chrome");
});

it("keeps how the page looks on the phone", async () => {
  localStorage.clear();
  const asked = vi.fn(async () => Response.json({ theme: "dark", theme_saved: true, turn_steps: "fold" }));
  const request = withOwnPreferences(asked);
  const read = async (response: Promise<Response>) => (await response).json();
  expect(await read(request("/api/v1/preferences"))).toMatchObject({ theme_saved: false, turn_steps: "fold" });
  const body = JSON.stringify({ theme: "light" });
  expect(await read(request("/api/v1/preferences", { method: "PUT", body }))).toMatchObject({ theme: "light", theme_saved: true });
  expect(await read(request("/api/v1/preferences"))).toMatchObject({ theme: "light" });
  expect(asked).toHaveBeenCalledTimes(2);
});

/** The relay and the computer behind it, as far as the link sees them. */
class FakeLine {
  static lines: FakeLine[] = [];
  static OPEN = 1;
  static CONNECTING = 0;
  static CLOSED = 3;
  readyState = 0;
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: ArrayBuffer }) => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;
  sent: Bytes[] = [];
  constructor(readonly url: string) { FakeLine.lines.push(this); }
  send(data: Bytes) { this.sent.push(data); }
  close() { this.readyState = 3; }
  end(code: number) { this.readyState = 3; this.onclose?.({ code }); }
}

const link = { current: null as Link | null };
beforeEach(() => { FakeLine.lines = []; vi.stubGlobal("WebSocket", FakeLine); });
afterEach(() => { link.current?.stop(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

async function connected() {
  const access: Access = { channel: "a".repeat(22), computer: counted(1), key: await newKey() };
  const [there, back] = await Promise.all([Cipher.of(counted(1)), Cipher.of(counted(2))]);
  // The handshake has a test of its own above; here both sides just know the keys.
  vi.spyOn(Initiator, "start").mockResolvedValue({
    hello: async () => text("hello"),
    finish: async () => ({ payload: encode({ computer: "Mac", version: "1", push_key: "" }),
      send: await Cipher.of(counted(1)), receive: await Cipher.of(counted(2)) }),
  } as unknown as Initiator);
  const paired = vi.fn();
  link.current = new Link(access, "secret", paired);
  link.current.start();
  const line = FakeLine.lines[0];
  line.readyState = 1;
  line.onopen!();
  const take = async () => {
    await vi.waitFor(() => expect(line.sent.length).toBeGreaterThan(0));
    return line.sent.shift()!;
  };
  await take();
  const say = async (...message: Parameters<typeof frame>) => {
    line.onmessage!({ data: (await back.seal(frame(...message))).buffer });
  };
  line.onmessage!({ data: text("answer").buffer });
  const hear = async () => parse(await there.open(await take()));
  expect(decode((await hear()).body)).toEqual({ visible: true });
  await say(KIND.control, 0, encode({ paired: "Phone" }));
  await vi.waitFor(() => expect(link.current!.state).toBe("connected"));
  expect(paired).toHaveBeenCalledOnce();
  return { link: link.current, line, say, hear };
}

it("asks the console like fetch does", async () => {
  const { link: here, say, hear } = await connected();
  const answer = here.request("/api/v1/sessions", { method: "POST", body: "{}", headers: { "Content-Type": "application/json" } });
  const asked = await hear();
  expect(decode(asked.body)).toEqual({ method: "POST", path: "/api/v1/sessions", type: "application/json" });
  expect(new TextDecoder().decode((await hear()).body)).toBe("{}");
  expect((await hear()).kind).toBe(KIND.end);
  await say(KIND.head, asked.stream, encode({ status: 201, headers: { "content-type": "application/json" } }));
  await say(KIND.data, asked.stream, text('{"ok":'));
  await say(KIND.data, asked.stream, text("true}"));
  await say(KIND.end, asked.stream);
  const response = await answer;
  expect([response.status, await response.json()]).toEqual([201, { ok: true }]);
});

it("asks a question again after the line was cut, and never repeats a change", async () => {
  const { link: here, line } = await connected();
  const change = here.request("/api/v1/sessions", { method: "POST", body: "{}" });
  const refused = expect(change).rejects.toThrow("lost");
  let answered = false;
  void here.request("/api/v1/sessions").then(() => { answered = true; }, () => undefined);
  await vi.waitFor(() => expect(line.sent.length).toBeGreaterThan(3));
  line.end(1006);
  await refused;
  await vi.waitFor(() => expect(FakeLine.lines.length).toBe(2), 3000);
  expect(answered).toBe(false);
  expect(here.state).toBe("lost");
});

it("passes on the events of a session in order, and says when they end", async () => {
  const { link: here, line, say, hear } = await connected();
  const heard: string[] = [];
  const socket: Socket = here.open("/api/v1/sessions/a/stream");
  socket.onmessage = ({ data }) => heard.push(data as string);
  socket.onclose = ({ code }) => heard.push(`closed ${code}`);
  const { stream, body } = await hear();
  expect(decode(body)).toEqual({ stream: "/api/v1/sessions/a/stream" });
  await say(KIND.head, stream, encode({ status: 101 }));
  await say(KIND.data, stream, text("a long "));
  await say(KIND.data, stream, text("event"));
  await say(KIND.end, stream);
  await say(KIND.data, stream, text("short"));
  await say(KIND.end, stream);
  await vi.waitFor(() => expect(heard).toEqual(["a long event", "short"]));
  line.end(1006);
  await vi.waitFor(() => expect(heard.at(-1)).toBe("closed 1006"));
});

it("stops trying once it is removed from the computer", async () => {
  const { link: here, line } = await connected();
  line.end(4403);
  await vi.waitFor(() => expect(here.state).toBe("refused"));
  here.wake();
  expect(FakeLine.lines).toHaveLength(1);
});

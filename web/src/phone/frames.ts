/** One message in the channel: a kind, the number of its stream, a body. See `infrastructure/remote/frames.py`. */

import { joined } from "./noise";

export const KIND = { open: 1, head: 2, data: 3, end: 4, close: 5, control: 6 } as const;
export type Kind = typeof KIND[keyof typeof KIND];

const HEAD = 5;
export const CHUNK = 32 * 1024;

export function frame(kind: Kind, stream: number, body: Uint8Array = new Uint8Array(0)): Uint8Array<ArrayBuffer> {
  const head = new Uint8Array(HEAD);
  const view = new DataView(head.buffer);
  view.setUint8(0, kind);
  view.setUint32(1, stream);
  return joined(head, body);
}

export type Message = { kind: number; stream: number; body: Uint8Array<ArrayBuffer> };

export function parse(message: Uint8Array<ArrayBuffer>): Message {
  const view = new DataView(message.buffer, message.byteOffset);
  return { kind: view.getUint8(0), stream: view.getUint32(1), body: message.slice(HEAD) };
}

export function encode(value: unknown): Uint8Array<ArrayBuffer> {
  return new Uint8Array(new TextEncoder().encode(JSON.stringify(value)));
}

export function decode<T>(body: Uint8Array): T {
  return JSON.parse(new TextDecoder().decode(body)) as T;
}

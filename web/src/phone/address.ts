/** What the code on the computer's screen says: whose key to expect there, and the secret to be let in with. */
export type Invitation = { channel: string; computer: Uint8Array<ArrayBuffer>; secret: string };

export function decodeKey(text: string): Uint8Array<ArrayBuffer> {
  const plain = atob(text.replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(plain, (sign) => sign.charCodeAt(0));
}

export function encodeKey(bytes: Uint8Array): string {
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function channelOf(path: string): string {
  return /^\/c\/([\w-]{22})\//.exec(path)?.[1] ?? "";
}

export function readInvitation(address: string): Invitation | null {
  try {
    const { pathname, hash } = new URL(address);
    const said = new URLSearchParams(hash.slice(1));
    const computer = decodeKey(said.get("k") ?? "");
    const channel = channelOf(pathname);
    const secret = said.get("i") ?? "";
    return channel && secret && computer.length === 32 ? { channel, computer, secret } : null;
  } catch {
    return null;
  }
}

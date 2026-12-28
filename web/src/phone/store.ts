import type { Access } from "./link";

/**
 * What this phone keeps, by the channel of the computer. Safari silently stores nothing for a key of this kind, so it
 * is kept encrypted with one of a kind that every browser can store and that cannot be read out.
 */
type Stored = {
  channel: string; computer: Access["computer"]; wrapper: CryptoKey; iv: BufferSource; secret: ArrayBuffer; open: ArrayBuffer;
};

const X25519 = { name: "X25519" };

function database(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const asked = indexedDB.open("wright-phone", 1);
    asked.onupgradeneeded = () => { asked.result.createObjectStore("computers", { keyPath: "channel" }); };
    asked.onsuccess = () => resolve(asked.result);
    asked.onerror = () => reject(asked.error);
  });
}

async function run<T>(mode: IDBTransactionMode, work: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const opened = await database();
  try {
    return await new Promise((resolve, reject) => {
      const change = opened.transaction("computers", mode);
      const asked = work(change.objectStore("computers"));
      change.oncomplete = () => resolve(asked.result);
      change.onabort = () => reject(change.error);
    });
  } finally {
    opened.close();
  }
}

export async function loadAccess(channel: string): Promise<Access | null> {
  const kept = await run<Stored | undefined>("readonly", (store) => store.get(channel));
  if (!kept?.wrapper) return null;
  const { wrapper, iv, secret, open, computer } = kept;
  const how = { name: "AES-GCM", iv };
  const [privateKey, publicKey] = await Promise.all([
    crypto.subtle.unwrapKey("pkcs8", secret, wrapper, how, X25519, false, ["deriveBits"]),
    crypto.subtle.importKey("raw", open, X25519, true, []),
  ]);
  return { channel, computer, key: { privateKey, publicKey } };
}

/** `access.key` has to be extractable. */
export async function saveAccess({ channel, computer, key }: Access): Promise<void> {
  const wrapper = await crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, false, ["wrapKey", "unwrapKey"]);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const [secret, open] = await Promise.all([
    crypto.subtle.wrapKey("pkcs8", key.privateKey, wrapper, { name: "AES-GCM", iv }),
    crypto.subtle.exportKey("raw", key.publicKey),
  ]);
  await run("readwrite", (store) => store.put({ channel, computer, wrapper, iv, secret, open } satisfies Stored));
}

export async function forgetAccess(channel: string): Promise<void> {
  await run("readwrite", (store) => store.delete(channel));
}

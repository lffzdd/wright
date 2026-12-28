/**
 * `Noise_IK_25519_AESGCM_SHA256`, the side that opens the channel. See https://noiseprotocol.org/noise.html;
 * the computer's side is `src/wright/core/noise.py`.
 */

type Bytes = Uint8Array<ArrayBuffer>;

const KEY = 32;
const TAG = 16;
export const MAX_MESSAGE = 65535;
const NAME = "Noise_IK_25519_AESGCM_SHA256";
const X25519 = { name: "X25519" };
const NOTHING = new Uint8Array(0);

export function joined(...parts: Uint8Array[]): Bytes {
  const whole = new Uint8Array(parts.reduce((size, part) => size + part.length, 0));
  let at = 0;
  for (const part of parts) {
    whole.set(part, at);
    at += part.length;
  }
  return whole;
}

export async function newKey(extractable = false): Promise<CryptoKeyPair> {
  return await crypto.subtle.generateKey(X25519, extractable, ["deriveBits"]) as CryptoKeyPair;
}

async function publicBytes(pair: CryptoKeyPair): Promise<Bytes> {
  return new Uint8Array(await crypto.subtle.exportKey("raw", pair.publicKey));
}

async function dh(own: CryptoKeyPair, other: Bytes): Promise<Bytes> {
  const key = await crypto.subtle.importKey("raw", other, X25519, false, []);
  return new Uint8Array(await crypto.subtle.deriveBits({ name: "X25519", public: key }, own.privateKey, KEY * 8));
}

async function hmac(key: Bytes, data: Bytes): Promise<Bytes> {
  const signer = await crypto.subtle.importKey("raw", key, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", signer, data));
}

async function hkdf(chain: Bytes, material: Bytes): Promise<[Bytes, Bytes]> {
  const secret = await hmac(chain, material);
  const first = await hmac(secret, new Uint8Array([1]));
  return [first, await hmac(secret, joined(first, new Uint8Array([2])))];
}

/** One direction of the channel. The number of a message is taken when it is called, so calls keep their order. */
export class Cipher {
  private count = 0;

  private constructor(private readonly key: CryptoKey) {}

  static async of(key: Bytes): Promise<Cipher> {
    return new Cipher(await crypto.subtle.importKey("raw", key, "AES-GCM", false, ["encrypt", "decrypt"]));
  }

  private parameters(bound: Bytes): AesGcmParams {
    const iv = new Uint8Array(12);
    new DataView(iv.buffer).setBigUint64(4, BigInt(this.count));
    this.count += 1;
    return { name: "AES-GCM", iv, additionalData: bound, tagLength: TAG * 8 };
  }

  async seal(plain: Bytes, bound: Bytes = NOTHING): Promise<Bytes> {
    return new Uint8Array(await crypto.subtle.encrypt(this.parameters(bound), this.key, plain));
  }

  async open(sealed: Bytes, bound: Bytes = NOTHING): Promise<Bytes> {
    return new Uint8Array(await crypto.subtle.decrypt(this.parameters(bound), this.key, sealed));
  }
}

export class Initiator {
  private hash = new Uint8Array(KEY);
  private chain = new Uint8Array(KEY);
  private cipher: Cipher | null = null;

  private constructor(
    private readonly own: CryptoKeyPair, private readonly other: Bytes, private readonly ephemeral: CryptoKeyPair,
  ) {}

  /** `other` is the public key of the one it calls. */
  static async start(
    own: CryptoKeyPair, other: Bytes, prologue: Bytes, ephemeral?: CryptoKeyPair,
  ): Promise<Initiator> {
    const state = new Initiator(own, other, ephemeral ?? await newKey());
    state.hash.set(new TextEncoder().encode(NAME));
    state.chain = state.hash.slice();
    await state.mixHash(prologue);
    await state.mixHash(other);
    return state;
  }

  private async mixHash(data: Bytes): Promise<void> {
    this.hash = new Uint8Array(await crypto.subtle.digest("SHA-256", joined(this.hash, data)));
  }

  private async mixKey(material: Bytes): Promise<void> {
    const [chain, key] = await hkdf(this.chain, material);
    this.chain = chain;
    this.cipher = await Cipher.of(key);
  }

  private async seal(plain: Bytes): Promise<Bytes> {
    const sealed = await this.cipher!.seal(plain, this.hash);
    await this.mixHash(sealed);
    return sealed;
  }

  async hello(payload: Bytes): Promise<Bytes> {
    const open = await publicBytes(this.ephemeral);
    await this.mixHash(open);
    await this.mixKey(await dh(this.ephemeral, this.other));
    const identity = await this.seal(await publicBytes(this.own));
    await this.mixKey(await dh(this.own, this.other));
    return joined(open, identity, await this.seal(payload));
  }

  /** The payload of the answer, and what seals and opens from now on. */
  async finish(answer: Bytes): Promise<{ payload: Bytes; send: Cipher; receive: Cipher }> {
    const open = answer.slice(0, KEY);
    await this.mixHash(open);
    await this.mixKey(await dh(this.ephemeral, open));
    await this.mixKey(await dh(this.own, open));
    const payload = await this.cipher!.open(answer.slice(KEY), this.hash);
    const [send, receive] = await hkdf(this.chain, NOTHING);
    return { payload, send: await Cipher.of(send), receive: await Cipher.of(receive) };
  }
}

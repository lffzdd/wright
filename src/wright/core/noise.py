"""``Noise_IK_25519_AESGCM_SHA256``: an encrypted channel between two parties of which one knows the other's key.

See https://noiseprotocol.org/noise.html. The names follow the specification. The page on the phone has the same in
``web/src/phone/noise.ts``. Messages must arrive in order and without gaps, as over one WebSocket.
"""

from __future__ import annotations

import hashlib
import hmac

from .lazy_import import lazy_module

exceptions = lazy_module("cryptography.exceptions")
x25519 = lazy_module("cryptography.hazmat.primitives.asymmetric.x25519")
aead = lazy_module("cryptography.hazmat.primitives.ciphers.aead")

_NAME = b"Noise_IK_25519_AESGCM_SHA256"
_KEY = 32
_TAG = 16
# The largest message the specification allows, and what fits into it.
MAX_MESSAGE = 65535
MAX_PLAIN = MAX_MESSAGE - _TAG


class NoiseError(ValueError):
    """A message that was not made with the right keys, or came out of order."""


def new_key() -> bytes:
    return x25519.X25519PrivateKey.generate().private_bytes_raw()


def public_key(private: bytes) -> bytes:
    return x25519.X25519PrivateKey.from_private_bytes(private).public_key().public_bytes_raw()


def _dh(private: bytes, public: bytes) -> bytes:
    try:
        return x25519.X25519PrivateKey.from_private_bytes(private).exchange(x25519.X25519PublicKey.from_public_bytes(public))
    except ValueError as exc:
        raise NoiseError("not a usable key") from exc


def _hkdf(chaining_key: bytes, material: bytes) -> tuple[bytes, bytes]:
    secret = hmac.digest(chaining_key, material, "sha256")
    first = hmac.digest(secret, b"\x01", "sha256")
    return first, hmac.digest(secret, first + b"\x02", "sha256")


class Cipher:
    """One direction of the channel."""

    def __init__(self, key: bytes) -> None:
        self._aead = aead.AESGCM(key)
        self._count = 0

    def _nonce(self) -> bytes:
        nonce = b"\0\0\0\0" + self._count.to_bytes(8, "big")
        self._count += 1
        return nonce

    def seal(self, plain: bytes, bound: bytes = b"") -> bytes:
        return self._aead.encrypt(self._nonce(), plain, bound)

    def open(self, sealed: bytes, bound: bytes = b"") -> bytes:
        try:
            return self._aead.decrypt(self._nonce(), sealed, bound)
        except (exceptions.InvalidTag, ValueError) as exc:
            raise NoiseError("the message cannot be read") from exc


class _Symmetric:
    def __init__(self, prologue: bytes, responder: bytes) -> None:
        self.chaining_key = self.hash = _NAME.ljust(_KEY, b"\0")
        self._cipher: Cipher | None = None
        self.mix_hash(prologue)
        self.mix_hash(responder)

    def mix_hash(self, data: bytes) -> None:
        self.hash = hashlib.sha256(self.hash + data).digest()

    def mix_key(self, material: bytes) -> None:
        self.chaining_key, key = _hkdf(self.chaining_key, material)
        self._cipher = Cipher(key)

    def seal(self, plain: bytes) -> bytes:
        assert self._cipher is not None
        sealed = self._cipher.seal(plain, self.hash)
        self.mix_hash(sealed)
        return sealed

    def open(self, sealed: bytes) -> bytes:
        assert self._cipher is not None
        plain = self._cipher.open(sealed, self.hash)
        self.mix_hash(sealed)
        return plain

    def split(self) -> tuple[Cipher, Cipher]:
        first, second = _hkdf(self.chaining_key, b"")
        return Cipher(first), Cipher(second)


class Initiator:
    """Who opens the channel, and knows the other's public key."""

    def __init__(self, private: bytes, responder: bytes, prologue: bytes, *, ephemeral: bytes | None = None) -> None:
        self._private = private
        self._responder = responder
        self._ephemeral = ephemeral or new_key()
        self._state = _Symmetric(prologue, responder)

    def hello(self, payload: bytes) -> bytes:
        state, public = self._state, public_key(self._ephemeral)
        state.mix_hash(public)
        state.mix_key(_dh(self._ephemeral, self._responder))
        identity = state.seal(public_key(self._private))
        state.mix_key(_dh(self._private, self._responder))
        return public + identity + state.seal(payload)

    def finish(self, answer: bytes) -> tuple[bytes, Cipher, Cipher]:
        """The payload of the answer, and what seals and opens from now on."""
        state, public = self._state, answer[:_KEY]
        state.mix_hash(public)
        state.mix_key(_dh(self._ephemeral, public))
        state.mix_key(_dh(self._private, public))
        payload = state.open(answer[_KEY:])
        send, receive = state.split()
        return payload, send, receive


class Responder:
    def __init__(self, private: bytes, prologue: bytes, *, ephemeral: bytes | None = None) -> None:
        self._private = private
        self._ephemeral = ephemeral or new_key()
        self._state = _Symmetric(prologue, public_key(private))
        self._other = self._other_ephemeral = b""

    def read(self, hello: bytes) -> tuple[bytes, bytes]:
        """The other's public key, which is proven by this, and the payload."""
        state = self._state
        self._other_ephemeral, identity = hello[:_KEY], hello[_KEY:_KEY * 2 + _TAG]
        state.mix_hash(self._other_ephemeral)
        state.mix_key(_dh(self._private, self._other_ephemeral))
        self._other = state.open(identity)
        state.mix_key(_dh(self._private, self._other))
        return self._other, state.open(hello[_KEY * 2 + _TAG:])

    def answer(self, payload: bytes) -> tuple[bytes, Cipher, Cipher]:
        """The answer, and what seals and opens from now on."""
        state, public = self._state, public_key(self._ephemeral)
        state.mix_hash(public)
        state.mix_key(_dh(self._ephemeral, self._other_ephemeral))
        state.mix_key(_dh(self._ephemeral, self._other))
        sealed = state.seal(payload)
        receive, send = state.split()
        return public + sealed, send, receive


__all__ = ["MAX_MESSAGE", "MAX_PLAIN", "Cipher", "Initiator", "NoiseError", "Responder", "new_key", "public_key"]

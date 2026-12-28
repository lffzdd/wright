"""Notifications to a phone's browser: Web Push (RFC 8030) with an encrypted message (RFC 8291) and a signed sender (RFC 8292)."""

from __future__ import annotations

import hmac
import json
import secrets
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from ...core.lazy_import import lazy_module
from ..persistence.remote_store import decoded, encoded

if TYPE_CHECKING:
    import httpx

jwt = lazy_module("jwt")
serialization = lazy_module("cryptography.hazmat.primitives.serialization")
ec = lazy_module("cryptography.hazmat.primitives.asymmetric.ec")
aead = lazy_module("cryptography.hazmat.primitives.ciphers.aead")

# The address comes from the phone. Only the services of the browsers are ever called.
_SERVICES = ("fcm.googleapis.com", ".push.apple.com", ".push.services.mozilla.com", ".notify.windows.com")
_CONTACT = "https://github.com/lffzdd/wright"
_KEPT_SECONDS = 3600


class PushGone(Exception):
    """The phone no longer takes notifications at this address."""


def _private(key: bytes) -> ec.EllipticCurvePrivateKey:
    order = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
    return ec.derive_private_key(int.from_bytes(key, "big") % (order - 1) + 1, ec.SECP256R1())


def _point(key: ec.EllipticCurvePrivateKey) -> bytes:
    """The public key as browsers write it."""
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def sender_key(key: bytes) -> str:
    """What a browser wants to know before it subscribes."""
    return encoded(_point(_private(key)))


def usable(subscription: Any) -> bool:
    try:
        address = urlsplit(subscription["endpoint"])
        host = address.hostname or ""
        keys = subscription["keys"]
        return (
            address.scheme == "https" and address.port in {None, 443}
            and any(host.endswith(name) if name.startswith(".") else host == name for name in _SERVICES)
            and len(decoded(keys["p256dh"])) == 65 and len(decoded(keys["auth"])) == 16
        )
    except (KeyError, TypeError, ValueError):
        return False


def encrypt(message: bytes, subscription: dict[str, Any], *, ephemeral: bytes | None = None, salt: bytes | None = None) -> bytes:
    keys = subscription["keys"]
    phone, secret = decoded(keys["p256dh"]), decoded(keys["auth"])
    salt = salt or secrets.token_bytes(16)
    own = ec.derive_private_key(int.from_bytes(ephemeral, "big"), ec.SECP256R1()) if ephemeral else ec.generate_private_key(ec.SECP256R1())
    public = _point(own)
    shared = own.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), phone))
    material = _expand(hmac.digest(secret, shared, "sha256"), b"WebPush: info\0" + phone + public, 32)
    root = hmac.digest(salt, material, "sha256")
    key, nonce = _expand(root, b"Content-Encoding: aes128gcm\0", 16), _expand(root, b"Content-Encoding: nonce\0", 12)
    return salt + (4096).to_bytes(4, "big") + bytes([len(public)]) + public + aead.AESGCM(key).encrypt(nonce, message + b"\x02", None)


def _expand(key: bytes, info: bytes, length: int) -> bytes:
    return hmac.digest(key, info + b"\x01", "sha256")[:length]


def send(subscription: dict[str, Any], message: dict[str, Any], key: bytes, *, client: httpx.Client) -> None:
    """Raises ``PushGone`` when the address is no longer good, ``httpx.HTTPError`` for another failure."""
    address = urlsplit(subscription["endpoint"])
    token = jwt.encode(
        {"aud": f"https://{address.hostname}", "exp": int(time.time()) + 12 * 3600, "sub": _CONTACT}, _private(key), "ES256",
    )
    answer = client.post(
        subscription["endpoint"], content=encrypt(json.dumps(message, ensure_ascii=False).encode(), subscription),
        headers={
            "Authorization": f"vapid t={token}, k={sender_key(key)}", "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream", "TTL": str(_KEPT_SECONDS), "Urgency": "high",
        },
    )
    if answer.status_code in {404, 410}:
        raise PushGone
    answer.raise_for_status()


__all__ = ["PushGone", "encrypt", "send", "sender_key", "usable"]

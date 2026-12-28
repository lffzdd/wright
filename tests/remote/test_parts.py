"""The encryption, what a phone may ask, notifications and the settings."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from wright.application.composition.remote import RemoteError, relay_address
from wright.core import noise
from wright.domain.policy.remote_access import (
    remote_request_allowed,
    remote_stream_allowed,
)
from wright.infrastructure.persistence.remote_store import decoded, encoded
from wright.infrastructure.remote import push
from wright.interfaces.qr import qr_rows, qr_text
from wright.interfaces.web.phone_notices import PhoneNotices

# Made with the ``noiseprotocol`` package, so both sides here agree with others too.
VECTOR = {name: bytes.fromhex(text) for name, text in json.loads((Path(__file__).parent / "noise_vector.json").read_text()).items()}
_PHONE, _COMPUTER, _E1, _E2 = (bytes(range(at, at + 32)) for at in (0, 32, 64, 96))


def test_the_handshake_is_the_published_one():
    phone = noise.Initiator(_PHONE, noise.public_key(_COMPUTER), b"wright", ephemeral=_E1)
    computer = noise.Responder(_COMPUTER, b"wright", ephemeral=_E2)
    assert phone.hello(b"hi") == VECTOR["hello"]
    assert computer.read(VECTOR["hello"]) == (noise.public_key(_PHONE), b"hi")
    answer, send, receive = computer.answer(b"yes")
    assert answer == VECTOR["answer"]
    payload, phone_send, phone_receive = phone.finish(answer)
    assert payload == b"yes"
    assert phone_send.seal(b"one") == VECTOR["first"] and receive.open(VECTOR["first"]) == b"one"
    assert send.seal(b"two") == VECTOR["back"] and phone_receive.open(VECTOR["back"]) == b"two"
    with pytest.raises(noise.NoiseError):
        phone_receive.open(VECTOR["back"])  # the same message once more


@pytest.mark.parametrize("change", [0, 40, 90])
def test_a_changed_hello_is_refused(change):
    hello = bytearray(VECTOR["hello"])
    hello[change] ^= 1
    with pytest.raises(noise.NoiseError):
        noise.Responder(_COMPUTER, b"wright").read(bytes(hello))


@pytest.mark.parametrize(("method", "address"), [
    ("GET", "/api/v1/sessions"), ("GET", "/api/v1/sessions/a/snapshot?x=1"), ("POST", "/api/v1/sessions/a/turns"),
    ("POST", "/api/v1/workspaces/a/sessions"), ("DELETE", "/api/v1/sessions/a"), ("GET", "/api/v1/settings"),
    ("POST", "/api/v1/workspaces/a/schedules/b/pause"), ("POST", "/api/v1/sessions/a/grants/b/revoke"),
    ("GET", "/api/v1/voice"), ("POST", "/api/v1/voice"),
])
def test_what_a_phone_may_ask(method, address):
    assert remote_request_allowed(method, address)


@pytest.mark.parametrize(("method", "address"), [
    ("GET", "/api/v1/settings/secrets"), ("PUT", "/api/v1/settings/secrets/A"), ("POST", "/api/v1/workspaces/a/terminals"),
    ("GET", "/api/v1/workspaces/a/terminals"), ("PUT", "/api/v1/settings"), ("PUT", "/api/v1/preferences"),
    ("POST", "/api/v1/settings/plugins"), ("PUT", "/api/v1/settings/remote"), ("POST", "/api/v1/settings/remote/invitation"),
    ("GET", "/api/v1/folders"), ("POST", "/api/v1/workspaces"), ("GET", "/api/v1/local-page"),
    ("POST", "/api/v1/sessions/a/file/open"), ("POST", "/api/v1/sessions/a/mcp/b/trust"), ("POST", "/api/v1/sessions/a/hooks/trust"),
    ("GET", "/api/v1/sessions/../settings/secrets"), ("GET", "/api/v1/sessions/%2e%2e/settings/secrets"),
    ("GET", "/api/v1/sessions/a%2f..%2f..%2fsettings/secrets"), ("GET", "http://evil/api/v1/sessions"),
    ("GET", "//evil/api/v1/sessions"), ("GET", "/"), ("OPTIONS", "/api/v1/sessions"), ("POST", "/api/v1/auth/exchange"),
])
def test_what_only_the_computer_may(method, address):
    assert not remote_request_allowed(method, address)


def test_which_streams_a_phone_may_open():
    assert remote_stream_allowed("/api/v1/sessions/a/stream?last_seq=3")
    assert not remote_stream_allowed("/api/v1/terminals/a/stream")
    assert not remote_stream_allowed("/api/v1/sessions/a/../../terminals/a/stream")


# The example of RFC 8291, section 5.
_SUBSCRIPTION = {"endpoint": "https://web.push.apple.com/abc", "keys": {
    "auth": "BTBZMqHH6r4Tts7J_aSIgg",
    "p256dh": "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
}}


def test_a_notification_is_encrypted_as_published():
    sent = push.encrypt(
        b"When I grow up, I want to be a watermelon", _SUBSCRIPTION,
        ephemeral=decoded("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), salt=decoded("DGv6ra1nlYgDCS1FRnbzlw"),
    )
    assert encoded(sent) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_"
        "yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
    )


def test_a_notification_that_nobody_takes_is_given_up():
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(410)

    with httpx.Client(transport=httpx.MockTransport(answer)) as client, pytest.raises(push.PushGone):
        push.send(_SUBSCRIPTION, {"title": "secret title"}, b"k" * 32, client=client)
    assert asked[0].headers["authorization"].startswith("vapid t=") and b"secret" not in asked[0].content


@pytest.mark.parametrize("endpoint", [
    "http://web.push.apple.com/a", "https://127.0.0.1/a", "https://evil.example/web.push.apple.com", "https://push.apple.com.evil.example/", "",
])
def test_only_push_services_are_called(endpoint):
    assert push.usable(_SUBSCRIPTION)
    assert not push.usable({**_SUBSCRIPTION, "endpoint": endpoint})
    assert not push.usable(None)


def test_a_phone_is_told_of_a_question_and_the_end():
    now: list = []
    notices = PhoneNotices(lambda: now)

    def see(*states: tuple[str, str]) -> list:
        now[:] = [SimpleNamespace(owner=SimpleNamespace(session_id=name), state=state, title=f"Task {name}") for name, state in states]
        return [(message["session"], message["body"]) for message in notices.look()]

    assert see(("a", "working"), ("b", "waiting")) == []
    assert see(("a", "waiting"), ("b", "waiting")) == [("b", "Needs your answer")]
    assert see(("a", "working"), ("b", "waiting")) == []  # answered at the computer; b was told of already
    assert see(("a", "unknown"), ("b", "idle")) == [("b", "Done")]
    assert see(("b", "idle")) == [("a", "Done")]
    assert see(("b", "idle")) == []


def test_the_address_of_a_relay():
    assert relay_address(" wright.example.com/ ") == "https://wright.example.com"
    assert relay_address("http://localhost:8790") == "http://localhost:8790"
    assert relay_address("") == ""
    for wrong in ("http://example.com", "https://example.com/path", "ftp://example.com", "https://", "https://a:b:c"):
        with pytest.raises(RemoteError):
            relay_address(wrong)


def test_a_code_for_the_camera():
    rows = qr_rows("https://wright.example.com/")
    assert len(rows) == len(rows[0]) and rows[0].startswith("1111111")
    assert len(qr_text("https://wright.example.com/").splitlines()) == (len(rows) + 5) // 2


def test_the_relay_says_it_listens_only_once_it_does():
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        ended = subprocess.run(
            [sys.executable, "-m", "wright.main", "relay", "--port", str(taken.getsockname()[1])],
            capture_output=True, text=True, timeout=60,
        )
    assert ended.returncode != 0 and not ended.stdout

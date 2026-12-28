"""A phone reaches the console through the relay, and nobody else does."""

from __future__ import annotations

import json
import time

import pytest
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

from tests.remote.conftest import STATIC, Computer, Served, wait_until
from tests.remote.phone import Phone, Refused
from wright.infrastructure.persistence import remote_store
from wright.infrastructure.persistence.remote_store import RemoteStore
from wright.infrastructure.remote.frames import Kind
from wright.interfaces.relay.server import OFFLINE, create_relay


@pytest.fixture
def phone(computer):
    here = Phone(computer.code())
    here.connect()
    yield here
    here.close()


def test_a_paired_phone_uses_the_console(computer, phone, console):
    status, body = phone.request("GET", "/api/v1/sessions?all=1")
    assert (status, body.decode()) == (200, f"GET sessions all=1 0 {console.url}")
    assert phone.request("POST", "/api/v1/sessions/one/turns", b"x" * 200_000)[1].startswith(b"POST sessions/one/turns  200000")
    assert phone.request("GET", "/api/v1/sessions/big/picture") == (200, b"p" * 300_000)
    [device] = computer.store.devices()
    assert device.name == "My phone"


def test_events_go_both_ways(phone):
    number = phone.open({"stream": "/api/v1/sessions/one/stream?last_seq=1"})
    assert phone.hear()[0] is Kind.HEAD

    def event() -> bytes:
        said = b""
        while True:
            kind, which, part = phone.hear()
            assert which == number
            if kind is Kind.END:
                return said
            assert kind is Kind.DATA
            said += part

    assert event().startswith(b"hello from one xxx")
    phone.say(Kind.DATA, number, b"a" * 10)
    phone.say(Kind.DATA, number, b"b" * 10)
    phone.say(Kind.END, number)
    assert event() == b"heard 20"
    phone.say(Kind.DATA, number, b"end")
    phone.say(Kind.END, number)
    kind, _, body = phone.hear()
    assert kind is Kind.CLOSE and json.loads(body) == {"code": 4000}


def test_an_upload_that_is_refused_does_not_stop_the_rest(phone):
    status, _ = phone.request("POST", "/api/v1/settings/secrets/KEY", b"x" * 5_000_000)
    assert status == 403
    assert phone.request("GET", "/api/v1/sessions")[0] == 200


def test_what_changes_the_computer_is_refused(phone):
    status, body = phone.request("POST", "/api/v1/workspaces/one/terminals", b"{}")
    assert status == 403 and json.loads(body)["detail"]["code"] == "error.remote_not_allowed"
    phone.open({"stream": "/api/v1/terminals/one/stream"})
    kind, _, body = phone.hear()
    assert kind is Kind.CLOSE and json.loads(body) == {"code": 1008}


def test_the_same_phone_comes_back_without_a_code(computer, phone):
    phone.close()
    again = Phone(f"{phone.page}#k={remote_store.encoded(phone.computer)}", key=phone.key)
    again.connect()
    assert again.request("GET", "/api/v1/sessions")[0] == 200
    again.close()


def test_a_stranger_is_refused(computer):
    code = computer.code()
    first = Phone(code)
    first.connect()
    first.close()
    with pytest.raises(Refused, match="expired"):
        Phone(code).connect()  # a code is good for one phone
    with pytest.raises(Refused, match="unpaired"):
        Phone(code).connect(invitation=False)
    assert len(computer.store.devices()) == 1


def test_an_old_code_is_refused(computer, monkeypatch):
    code = computer.code()
    now = time.time()
    monkeypatch.setattr(remote_store.time, "time", lambda: now + remote_store.INVITATION_SECONDS + 1)
    with pytest.raises(Refused, match="expired"):
        Phone(code).connect()


def test_a_repeated_first_message_pairs_nobody(computer):
    """The relay sees the first message, and could send it once more."""
    phone = Phone(computer.code())
    phone.connect()
    computer.store.remove(remote_store.encoded(remote_store.noise.public_key(phone.key)))
    relay = computer.relay
    copy = connect(f"{relay.replace('http', 'ws')}/relay/phone/{phone.channel}", origin=relay, proxy=None).__enter__()  # type: ignore[arg-type]
    copy.send(phone.hello)
    copy.recv(5)
    # The computer hangs up right after its refusal, perhaps before this is sent.
    with pytest.raises(ConnectionClosed):
        copy.send(b"\0" * 40)
        copy.recv(5)
    assert computer.store.devices() == []


def test_a_removed_phone_is_out_at_once(computer, phone):
    [device] = computer.store.devices()
    RemoteStore(computer.store._folder).remove(device.key)  # by another process
    with pytest.raises(ConnectionClosed) as closed:
        phone.hear()
    assert closed.value.rcvd is not None and closed.value.rcvd.code == 4403
    with pytest.raises(Refused, match="unpaired"):
        phone.connect(invitation=False)


def test_the_page_on_the_home_screen_takes_the_place_of_the_first(computer, phone):
    phone.secret = phone.control(move=True)["move"]
    moved = Phone(f"{phone.page}#k={remote_store.encoded(phone.computer)}&i={phone.secret}", name="Home screen")
    moved.connect()
    assert [device.name for device in computer.store.devices()] == ["Home screen"]
    moved.close()


def test_both_come_back_after_the_relay_was_away(computer, phone, relay):
    relay.stop()
    with pytest.raises(ConnectionClosed):
        phone.hear()
    # The phone may notice before the computer does.
    wait_until(lambda: computer.store.status()["state"] != "connected", "the computer did not notice")
    relay.start()
    wait_until(lambda: computer.store.status()["state"] == "connected", "the computer did not come back")
    phone.connect(invitation=False)
    assert phone.request("GET", "/api/v1/sessions")[0] == 200


def test_the_relay_asks_for_its_password(console, tmp_path):
    relay = Served(lambda: create_relay(STATIC, password="open sesame"))
    try:
        wrong = Computer(relay.url, console.url, tmp_path / "a", "nonsense").start()
        assert wrong.store.status()["state"] == "failed" and "password" in wrong.store.status()["problem"]
        wrong.bridge.stop()
        right = Computer(relay.url, console.url, tmp_path / "b", "open sesame").start()
        assert right.store.status()["state"] == "connected"
        right.bridge.stop()
    finally:
        relay.stop()


def test_a_computer_that_is_away_is_said_so(computer):
    address = f"{computer.relay.replace('http', 'ws')}/relay/phone/{'a' * 22}"
    line = connect(address, origin=computer.relay, proxy=None).__enter__()  # type: ignore[arg-type]
    with pytest.raises(ConnectionClosed) as closed:
        line.recv(5)
    assert closed.value.rcvd is not None and closed.value.rcvd.code == OFFLINE


def test_nobody_takes_the_channel_of_another_computer(computer, tmp_path):
    channel, other = computer.store.identity().channel, RemoteStore(tmp_path / "other").identity()
    line = connect(f"{computer.relay.replace('http', 'ws')}/relay/computer/{channel}", proxy=None).__enter__()
    challenge = json.loads(line.recv(5))["challenge"]
    from wright.infrastructure.remote.bridge import signed

    line.send(json.dumps({
        "key": remote_store.encoded(other.signing_public),
        "signature": remote_store.encoded(other.signer.sign(signed(channel, challenge))),
    }))
    with pytest.raises(ConnectionClosed):
        line.recv(5)


def test_the_relay_sees_nothing_of_what_is_said(computer, phone):
    sent = []
    before = phone.line.send
    phone.line.send = lambda data: (sent.append(data), before(data))
    phone.request("POST", "/api/v1/sessions/one/turns", b"my secret plan")
    assert sent and all(b"secret" not in data and b"turns" not in data for data in sent)

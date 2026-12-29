"""The console that serves the phones: turning it on and off, one at a time, and who is notified."""

from __future__ import annotations

import httpx
import pytest
from websockets.exceptions import ConnectionClosed

from tests.remote.conftest import wait_until
from tests.remote.phone import Phone
from wright.application.composition import remote as module
from wright.application.composition.remote import (
    RemoteAccess,
    RemoteError,
    RemoteHost,
)
from wright.infrastructure.persistence.remote_store import RemoteStore

SUBSCRIPTION = {"endpoint": "https://web.push.apple.com/abc", "keys": {
    "auth": "BTBZMqHH6r4Tts7J_aSIgg",
    "p256dh": "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
}}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(module, "_POLL_SECONDS", 0.05)
    monkeypatch.setattr(module, "_LOOK_SECONDS", 0.05)


@pytest.fixture
def host(home, console):
    news: list = []
    here = RemoteHost(console.url, "signed=in", version="1", look=lambda: [news.pop()] if news else [])
    here.news = news  # type: ignore[attr-defined]
    here.start()
    yield here
    here.close()


def state() -> str:
    return RemoteAccess().view()["state"]


def test_it_follows_the_settings(host, relay):
    access = RemoteAccess()
    assert state() == "off"
    with pytest.raises(RemoteError):
        access.change(enabled=True)  # no relay yet
    with pytest.raises(RemoteError):
        access.invite()
    access.change(relay=relay.url)
    access.change(enabled=True)
    wait_until(lambda: state() == "connected", "it was not turned on")
    phone = Phone(access.invite()["url"])
    phone.connect()
    assert phone.request("GET", "/api/v1/sessions")[0] == 200
    access.change(enabled=False)
    with pytest.raises(ConnectionClosed):
        phone.hear()
    assert state() == "off"
    assert [device["name"] for device in access.view()["devices"]] == ["My phone"]


def test_a_second_console_takes_over_when_the_first_ends(host, relay, console):
    RemoteAccess().change(enabled=True, relay=relay.url)
    wait_until(lambda: state() == "connected", "it was not turned on")
    second = RemoteHost(console.url, "signed=in", version="1", look=list)
    second.start()
    try:
        host.close()
        wait_until(lambda: state() == "connected", "nobody took over")
    finally:
        second.close()
    assert state() == "off"


def test_who_is_notified(host, relay, monkeypatch):
    sent: list = []
    monkeypatch.setattr(module.push, "send", lambda subscription, message, key, client: sent.append(message["title"]))
    access = RemoteAccess()
    access.change(enabled=True, relay=relay.url)
    wait_until(lambda: state() == "connected", "it was not turned on")
    phone = Phone(access.invite()["url"])
    phone.connect()
    assert phone.control(push={"endpoint": "https://127.0.0.1/", "keys": {}}, ping=1) == {"pong": 1}  # not a push service
    assert not access.view()["devices"][0]["notifications"]
    assert phone.control(push=SUBSCRIPTION) == {"push": True}
    host.news.append({"title": "seen on the page"})
    wait_until(lambda: not host.news, "nobody looked")
    phone.control(visible=False, ping=2)
    host.news.append({"title": "told"})
    wait_until(lambda: sent, "the phone was not told")
    assert sent == ["told"]

    tries: list = []

    def refused_once(subscription, message, key, client):
        tries.append(message["title"])
        if len(tries) == 1:
            raise httpx.ConnectError("no network")

    monkeypatch.setattr(module.push, "send", refused_once)
    host.news.append({"title": "after a while"})
    wait_until(lambda: len(tries) == 2, "it was not tried again")
    assert tries == ["after a while", "after a while"]

    def gone(*_args, **_named):
        raise module.push.PushGone

    monkeypatch.setattr(module.push, "send", gone)
    host.news.append({"title": "too late"})
    wait_until(lambda: RemoteStore().devices()[0].push is None, "the address was kept")
    phone.close()

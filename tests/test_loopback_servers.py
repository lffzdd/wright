"""The small servers a sign-in opens on this machine start at once, however slow name lookups are."""

import socket

import pytest

from wright.infrastructure.chatgpt.oauth import LoopbackListener
from wright.infrastructure.tools.mcp_oauth import OAuthBrowser


@pytest.fixture(autouse=True)
def no_reverse_lookup(monkeypatch):
    def lookup(*_args):
        raise AssertionError("looked up a host name, which can take half a minute")

    monkeypatch.setattr(socket, "getfqdn", lookup)
    monkeypatch.setattr(socket, "gethostbyaddr", lookup)


def test_the_chatgpt_sign_in_listener():
    listener = LoopbackListener()
    listener.start()
    listener.stop()
    assert listener.redirect_uri.startswith("http://127.0.0.1:")


def test_the_mcp_sign_in_listener():
    browser = OAuthBrowser()
    browser.close()
    assert browser.redirect_uri.startswith("http://127.0.0.1:")

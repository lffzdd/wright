"""MCP OAuth credentials. Connecting and calling are tested with real servers in tests/mcp_servers."""

from __future__ import annotations

import asyncio

from mcp.shared.auth import OAuthToken

from wright.infrastructure.tools.mcp_oauth import OAuthStorage


def test_browser_oauth_keeps_previous_credentials_until_probe_succeeds(tmp_path):
    config = tmp_path / "mcp.json"
    url = "https://example.test/mcp"
    original = OAuthStorage(config, "origin", url)
    first = OAuthToken(access_token="first", token_type="Bearer")
    replacement = OAuthToken(access_token="replacement", token_type="Bearer")
    asyncio.run(original.set_tokens(first))

    browser = OAuthStorage(config, "origin", url, staged=True)
    assert asyncio.run(browser.get_tokens()) is None
    asyncio.run(browser.set_tokens(replacement))
    assert asyncio.run(original.get_tokens()) == first

    browser.commit()
    assert asyncio.run(original.get_tokens()) == replacement

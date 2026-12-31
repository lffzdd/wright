"""Settings and Permissions against the real Web server."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler
from threading import Thread

import pytest

from wright.core.loopback import ThreadingLoopbackHTTPServer

from .conftest import ENABLED, tool_call

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")
expect = pytest.importorskip("playwright.sync_api").expect


def open_settings(page):
    page.get_by_role("button", name="Settings", exact=True).click()
    dialog = page.get_by_role("dialog", name="Settings", exact=True)
    expect(dialog).to_be_visible()
    return dialog


def test_settings_reopening_and_failed_save(page):
    dialog = open_settings(page)
    auto_title = dialog.get_by_role("switch", name="Name sessions automatically")
    expect(auto_title).to_be_checked()
    auto_title.click()
    expect(auto_title).not_to_be_checked()
    expect(dialog.locator(".set-head .set-saved.show")).to_contain_text("Saved")
    dialog.get_by_role("button", name="Close settings").click()
    expect(dialog).not_to_be_visible()
    expect(open_settings(page).get_by_role("switch", name="Name sessions automatically")).not_to_be_checked()

    for page_name, tabs in (("Models", ("Providers", "Context & cost")), ("Memory", ()),
                            ("Knowledge base", ()), ("Advanced", ())):
        dialog.get_by_role("tab", name=page_name, exact=True).click()
        expect(dialog.get_by_role("tabpanel", name=page_name, exact=True)).to_be_visible()
        for tab in tabs:
            dialog.locator(".set-part-tabs").get_by_role("tab", name=tab, exact=True).click()
            expect(dialog.locator(".set-part-tabs").get_by_role("tab", name=tab, exact=True)).to_have_attribute("aria-selected", "true")
    dialog.get_by_role("button", name="Close settings").click()

    page.get_by_role("navigation", name="Capabilities").get_by_role("button", name="Tools").click()
    tools = page.get_by_role("region", name="Tools", exact=True)
    tools.get_by_role("button", name="Tools of Run commands").click()
    timeout = tools.get_by_role("textbox", name="Command time limit")
    timeout.fill("-1")
    timeout.press("Enter")
    expect(tools.get_by_role("alert")).to_contain_text("at least 0")
    for tab in ("MCP", "Skills", "Plugins", "Built-in"):
        tools.get_by_role("tab", name=tab, exact=True).click()
        expect(tools.get_by_role("tab", name=tab, exact=True)).to_have_attribute("aria-selected", "true")


def test_host_network_and_http_approval_stay_independent(stack, console):
    class LocalEndpoint(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"permission acceptance")

    page = console.page
    console.new_task()
    stack.script([{"content": "Settings migration fixture ready.", "finish_reason": "stop"}])
    console.send("prepare the session")
    expect(page.get_by_text("Settings migration fixture ready.", exact=True)).to_be_visible()
    inspector = page.locator("#workspace-inspector")
    if not inspector.is_visible():
        page.get_by_role("button", name="Open inspector").click()
    inspector.locator('[data-panel="permissions"]').click()
    permission = inspector.locator("#inspector-panel-permissions")
    host = permission.get_by_role("radio", name="Host (no sandbox)")
    expect(host).to_be_enabled()
    host.click()
    expect(host).to_be_checked()
    expect(permission.get_by_text("Host Shell has network access", exact=True)).to_be_visible()
    sandbox = permission.get_by_role("radio", name="Sandbox (default)")
    sandbox.click()
    expect(sandbox).to_be_checked()
    host.click()
    expect(host).to_be_checked()
    settings = open_settings(page)
    settings.get_by_role("tab", name="Permissions", exact=True).click()
    default_backend = settings.get_by_role("radiogroup", name="Where commands run")
    expect(default_backend.get_by_role("radio", name="Sandbox")).to_be_checked()
    settings.get_by_role("button", name="Close settings").click()
    expect(host).to_be_checked()

    server = ThreadingLoopbackHTTPServer(("127.0.0.1", 0), LocalEndpoint)
    runner = Thread(target=server.serve_forever, daemon=True)
    runner.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/"
        stack.script([
            {"tool_calls": [tool_call("settings-http", "web_fetch", {"url": url})]},
            {"content": "HTTP approval path finished.", "finish_reason": "stop"},
        ])
        console.send("try the controlled HTTP service")
        pending = permission.locator(".pm-pend")
        expect(pending).to_be_visible(timeout=10_000)
        expect(host).to_be_disabled()
        pending.get_by_role("button", name="Allow once", exact=False).first.click()
        expect(pending).not_to_be_visible(timeout=10_000)
        expect(page.get_by_text("HTTP approval path finished.", exact=True)).to_be_visible()
    finally:
        server.shutdown()
        server.server_close()
        runner.join(timeout=2)


def test_local_image_backend_roundtrip(page):
    dialog = open_settings(page)
    dialog.get_by_role("tab", name="Models", exact=True).click()
    picker = dialog.get_by_role("button", name="Image model", exact=True)
    for name in ("Codex CLI", "Antigravity CLI"):
        picker.scroll_into_view_if_needed()
        picker.click()
        page.get_by_role("menuitemradio", name=name, exact=True).click()
        expect(picker).to_contain_text(name)
        expect(dialog.locator(".set-head .set-saved.show")).to_contain_text("Saved")
        expect(dialog.get_by_text("Image quality", exact=True)).to_have_count(0)
    dialog.get_by_role("button", name="Close settings").click()
    page.reload()
    open_settings(page).get_by_role("tab", name="Models", exact=True).click()
    expect(picker).to_contain_text("Antigravity CLI")
    picker.scroll_into_view_if_needed()
    picker.click()
    page.get_by_role("menuitemradio", name="Not used", exact=True).click()
    expect(dialog.locator(".set-head .set-saved.show")).to_contain_text("Saved")

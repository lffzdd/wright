"""A phone's browser that uses the console of a computer through a relay."""

from __future__ import annotations

import os
import re
import subprocess
import sys

import pytest

from .conftest import ENABLED, _free_port, tool_call

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")


class Relay:
    def __init__(self) -> None:
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.process: subprocess.Popen | None = None

    def start(self) -> None:
        self.process = subprocess.Popen(
            [sys.executable, "-m", "wright.main", "relay", "--port", str(self.port)],
            env={**os.environ, "WRIGHT_RELAY_PASSWORD": "only-for-this-test"}, stdout=subprocess.PIPE, text=True,
        )
        assert self.process.stdout is not None
        assert str(self.port) in self.process.stdout.readline()

    def stop(self) -> None:
        if self.process is not None:
            self.process.terminate()
            self.process.wait(10)
            self.process = None


@pytest.fixture
def relay():
    here = Relay()
    here.start()
    yield here
    here.stop()


@pytest.fixture
def phone(driver, page):
    """A window of its own, with what a phone has and no sign-in of the computer's page.

    With ``WRIGHT_E2E_PHONE=webkit`` it is the engine of an iPhone (``playwright install webkit``).
    """
    from playwright.sync_api import expect

    expect.set_options(timeout=20_000)
    browser = page.context.browser
    if other := os.environ.get("WRIGHT_E2E_PHONE"):
        browser = getattr(driver, other).launch()
    context = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    yield context.new_page()
    context.close()
    if other:
        browser.close()


def _open_phones(page) -> None:
    page.get_by_role("button", name=re.compile("^Settings")).first.click()
    page.get_by_role("textbox", name="Relay", exact=True).scroll_into_view_if_needed()


def _code(page) -> str:
    """The address the shown code stands for."""
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.get_by_role("button", name="Pair a phone").click()
    page.get_by_role("button", name="Copy the address").click()
    return page.evaluate("navigator.clipboard.readText()")


def _notify(phone, origin: str) -> None:
    """What the phone's push service delivers becomes a notification. Only Chromium can stand in for the service."""
    phone.context.grant_permissions(["notifications"], origin=origin)
    session = phone.context.new_cdp_session(phone)
    known: list[dict] = []
    session.on("ServiceWorker.workerRegistrationUpdated", lambda event: known.extend(event["registrations"]))
    session.send("ServiceWorker.enable")
    phone.wait_for_timeout(300)
    session.send("ServiceWorker.deliverPushMessage", {
        "origin": origin, "registrationId": known[0]["registrationId"],
        "data": '{"title": "A task", "body": "Done", "session": "s1"}',
    })
    phone.wait_for_function("""async () => {
        const [shown] = await (await navigator.serviceWorker.ready).getNotifications();
        return shown && shown.title === "A task" && shown.body === "Done" && shown.data.session === "s1";
    }""")


def test_a_phone_pairs_works_and_is_removed(stack, console, relay, phone, request):
    from playwright.sync_api import expect

    # Turning it on starts the console that stays; it has to go with the test.
    request.addfinalizer(lambda: subprocess.run(
        [sys.executable, "-m", "wright.main", "background", "stop"], env=stack.web.env, check=False, timeout=60))
    page = console.page
    _open_phones(page)
    page.get_by_role("textbox", name="Relay", exact=True).fill(relay.url)
    page.keyboard.press("Enter")
    page.get_by_label("Relay password").fill("only-for-this-test")
    page.keyboard.press("Enter")
    switch = page.get_by_role("switch", name="Use from a phone")
    expect(switch).to_be_enabled()
    switch.click()
    expect(page.get_by_role("button", name="Pair a phone")).to_be_visible(timeout=60_000)
    address = _code(page)

    asked: list[str] = []
    phone.on("request", lambda sent: asked.append(sent.url))
    phone.goto(address)
    box = phone.get_by_placeholder("Instruct the agent", exact=False)
    expect(box).to_be_visible()
    expect(page.get_by_role("img", name="Code to pair a phone")).to_have_count(0)
    assert "i=" not in phone.url and all("#" not in url and "i=" not in url for url in asked)

    # A message, an approval, and the answer.
    stack.script([
        {"tool_calls": [tool_call("c1", "write", {"file": "from-the-phone.txt", "content": "hello\n"})]},
        {"content": "Made the file from the phone."},
    ])
    box.fill("make a file")
    phone.get_by_role("button", name="Send", exact=True).click()
    phone.get_by_role("button", name=re.compile("^Allow once")).first.click()
    expect(phone.get_by_text("Made the file from the phone.")).to_be_visible()
    assert (stack.workspace / "from-the-phone.txt").exists()

    # The relay restarts; the page finds its way back and goes on.
    relay.stop()
    expect(phone.get_by_text("No connection")).to_be_visible()
    relay.start()
    expect(phone.get_by_text("No connection")).to_have_count(0, timeout=60_000)
    expect(phone.get_by_text("Reconnecting")).to_have_count(0)
    stack.script([{"content": "Still here."}])
    box.fill("are you there?")
    phone.get_by_role("button", name="Send", exact=True).click()
    expect(phone.get_by_text("Still here.")).to_be_visible(timeout=30_000)

    # Loaded again it needs no code. What is on the computer only is not offered.
    phone.reload()
    expect(phone.get_by_text("Still here.")).to_be_visible(timeout=30_000)
    phone.get_by_role("button", name="Open sessions").first.click()
    expect(phone.get_by_role("button", name="Memory", exact=False)).to_have_count(0)
    phone.locator(".settings-trigger").click()
    expect(phone.get_by_role("dialog")).to_contain_text("only on the computer")
    phone.get_by_role("button", name="Close", exact=True).click()

    if not os.environ.get("WRIGHT_E2E_PHONE"):
        _notify(phone, relay.url)

    page.get_by_role("button", name=re.compile("^Remove ")).click()
    page.get_by_role("button", name="Confirm", exact=True).click()
    expect(phone.get_by_text("This phone is not paired")).to_be_visible()
    phone.reload()
    expect(phone.get_by_text("This phone is not paired")).to_be_visible()


def test_a_code_somebody_else_used_opens_nothing(stack, console, relay, phone):
    from playwright.sync_api import expect

    phone.goto(f"{relay.url}/c/{'a' * 22}/")
    expect(phone.get_by_text("This phone is not paired")).to_be_visible()
    phone.get_by_label("Or paste the address").fill("nonsense")
    phone.get_by_role("button", name="Pair", exact=True).click()
    expect(phone.get_by_role("alert")).to_be_visible()

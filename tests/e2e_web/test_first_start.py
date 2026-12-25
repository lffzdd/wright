"""A new installation: nothing is connected, and the console leads to the first answer."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from .conftest import ENABLED, HERE, WebServer, _free_port

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run the browser tests")


@pytest.fixture
def new_installation(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    queue, port = tmp_path / "queue.json", _free_port()
    queue.write_text(json.dumps([{"content": "Hello from the first model."}]))
    env = {**os.environ, "FAKE_LLM_QUEUE": str(queue), "FAKE_LLM_LOG": str(tmp_path / "requests.jsonl")}
    model = subprocess.Popen([sys.executable, str(HERE / "fake_llm.py"), str(port)], env=env)
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "providers.json").write_text(json.dumps(
        {"providers": {"fake": {"name": "Fake", "base_url": f"http://127.0.0.1:{port}/v1"}}}
    ))
    web = WebServer(tmp_path, workspace)
    for name in [name for name in web.env if name.endswith("_API_KEY") or name in ("OPENAI_MODEL", "WRIGHT_MODEL")]:
        del web.env[name]
    try:
        yield web.start()
    finally:
        web.stop()
        model.terminate()
        model.wait(timeout=10)


def test_connecting_a_provider_is_enough_to_send_the_waiting_message(new_installation):
    playwright_api = pytest.importorskip("playwright.sync_api")
    with playwright_api.sync_playwright() as driver:
        browser = driver.chromium.launch()
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        waiting = []
        page.route("**/api/v1/project", lambda route: waiting.append(route), times=1)
        page.goto(new_installation)
        box = page.get_by_placeholder("Instruct the agent", exact=False)
        box.fill("Say hello")
        # Typed before the project is known, it stays with the cursor in it.
        page.wait_for_timeout(500)
        waiting[0].continue_()
        page.get_by_text("Connect a model first").wait_for()
        page.wait_for_timeout(500)
        page.keyboard.press("Enter")
        page.get_by_text("No model is chosen yet").wait_for()

        page.get_by_role("button", name="Connect a model").click()
        page.locator(".provider-list li", has_text="Fake").locator(".prov-head").click()
        key = page.get_by_label("Value for FAKE_API_KEY")
        key.fill("sk-e2e")
        key.press("Enter")
        page.locator(".provider-list li", has_text="Fake").get_by_text("Main model").wait_for(timeout=60_000)
        page.keyboard.press("Escape")

        page.get_by_text("No model is chosen yet").wait_for(state="hidden")
        assert box.input_value() == "Say hello"
        box.press("Enter")
        page.get_by_text("Hello from the first model.").wait_for(timeout=30_000)
        browser.close()

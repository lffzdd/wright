"""Holding to talk in a real browser, with a tone for a voice and a speech server of one's own."""

from __future__ import annotations

import io
import json
import struct
import threading
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from .conftest import ENABLED

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1")


@pytest.fixture
def speech():
    """Answers every recording with the same words and keeps what it was sent."""
    received: list[bytes] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            received.append(self.rfile.read(int(self.headers["content-length"])))
            answer = json.dumps({"text": "fix the type script"}).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port, received
    server.shutdown()


# Chromium's own pretended microphone hangs on some Macs, so the page is given a tone in its place.
_MICROPHONE = """navigator.mediaDevices.getUserMedia = async () => {
  const context = new AudioContext(), tone = context.createOscillator(), target = context.createMediaStreamDestination();
  tone.connect(target); tone.start();
  return target.stream;
}"""


@pytest.fixture
def talking(driver):
    browser = driver.chromium.launch()
    page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
    page.add_init_script(_MICROPHONE)
    yield page
    browser.close()


def test_what_is_said_while_the_button_is_held_is_written_into_the_message(stack, talking, speech):
    port, received = speech
    page = talking
    page.goto(stack.url)
    button = page.get_by_role("button", name="Dictate", exact=False)
    page.get_by_text("No conversations yet").wait_for()  # the page has settled
    page.wait_for_timeout(800)

    # Without a model it says where to choose one, before anything is recorded.
    button.hover()
    page.mouse.down()
    page.get_by_role("alert").get_by_text("No speech model is chosen yet").wait_for()
    page.mouse.up()

    home = stack.root / "home"
    providers = json.loads((home / "providers.json").read_text())
    providers["providers"]["own"] = {"name": "Own speech", "base_url": f"http://127.0.0.1:{port}/v1", "key_env": ""}
    (home / "providers.json").write_text(json.dumps(providers))
    (home / "settings.json").write_text(json.dumps({"voice": {"model": "own/whisper"}}))

    text = page.get_by_placeholder("Instruct the agent", exact=False)
    text.fill("Please ")
    page.keyboard.down("Control")
    page.keyboard.down("m")
    page.get_by_text("Let go to write it down. Own speech gets the recording.").wait_for()
    page.wait_for_timeout(1200)
    page.keyboard.up("m")
    page.keyboard.up("Control")
    playwright_api = pytest.importorskip("playwright.sync_api")
    playwright_api.expect(text).to_have_value("Please fix the TypeScript", timeout=10_000)

    [body] = received
    assert b"whisper" in body
    audio = body[body.index(b"RIFF"):]
    with wave.open(io.BytesIO(audio)) as recorded:
        assert (recorded.getnchannels(), recorded.getframerate()) == (1, 16_000)
        assert 0.8 < recorded.getnframes() / 16_000 < 5
        loudest = max(abs(level) for (level,) in struct.iter_unpack("<h", recorded.readframes(12_000)))
    assert loudest > 1000  # it is the tone, not silence

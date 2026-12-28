"""Talking into the message of a terminal, without a microphone."""

from __future__ import annotations

import asyncio
import io
import os
import sys
import threading
import time
import wave
from types import SimpleNamespace

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from wright.common.errors import coded
from wright.domain.gateway.microphone import MicrophoneError
from wright.domain.model.voice import MAX_SECONDS
from wright.infrastructure.llm.speech_api import SpeechError
from wright.infrastructure.runtime import microphone
from wright.interfaces import dictation
from wright.interfaces.cli.main_prompt import main_prompt, terminal_dictation
from wright.interfaces.dictation import Dictation, TalkKey
from wright.interfaces.i18n import t
from wright.interfaces.tui.app import WrightTUI
from wright.interfaces.tui.composer import MultilineComposer
from wright.interfaces.tui.renderer import TUIRenderer


class FakeMicrophone:
    level, seconds, heard, over = 0.5, 3.0, True, False

    def __init__(self):
        self.closed = 0

    def stop(self):
        return b"sound"

    def cancel(self):
        self.closed += 1


@pytest.fixture
def voice(monkeypatch):
    """What there is to talk into; ``answers`` are the texts, or errors, that come back."""
    made = SimpleNamespace(microphone=FakeMicrophone(), answers=["fix useReducer"], sent=[])

    def write_down(_project, audio, *, workspace):
        made.sent.append((audio, workspace))
        answer = made.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(dictation, "chosen_speech_model", lambda _project: SimpleNamespace(provider_name="Flow"))
    monkeypatch.setattr(dictation, "open_microphone", lambda: made.microphone)
    monkeypatch.setattr(dictation, "spoken_text", write_down)
    monkeypatch.setattr(dictation, "_TICK", 0.005)
    return made


def talk(steps):
    """Run ``steps`` with a dictation, and give what it showed, wrote and complained about."""
    shown, written, problems = [], [], []

    async def run():
        talking = Dictation(lambda: (None, None), show=shown.append, insert=written.append, problem=problems.append)
        await steps(talking)
        for _ in range(400):
            if not talking.active:
                break
            await asyncio.sleep(0.005)
        assert not talking.active

    asyncio.run(run())
    return shown, written, problems


async def until(condition):
    for _ in range(400):
        if condition():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("nothing happened")


def test_a_held_key_ends_when_it_is_let_go_and_a_second_press_ends_at_once():
    now = [0.0]
    held = TalkKey(lambda: now[0])
    assert not held.ended
    for now[0] in (0.5, 0.53, 0.56, 0.6):  # a key repeats after a delay, then fast
        held.press()
        assert not held.ended
    assert held.held
    now[0] = 0.9
    assert not held.ended
    now[0] = 1.0
    assert held.ended

    now[0] = 0.0
    pressed = TalkKey(lambda: now[0])
    now[0] = 60.0
    assert not pressed.ended  # hands free
    pressed.press()
    now[0] = 60.3
    assert pressed.ended and not pressed.held


def test_the_words_are_written_and_the_microphone_is_closed(voice):
    async def steps(talking):
        talking.press()
        await until(lambda: talking.recording)
        await asyncio.sleep(0.02)
        talking.finish()

    shown, written, problems = talk(steps)
    assert written == ["fix useReducer"] and not problems
    assert "0:03" in shown[0] and "Flow" in shown[0]
    assert t("voice.writing", provider="Flow") in shown and shown[-1] is None
    assert voice.microphone.closed


def test_a_discarded_recording_is_not_sent(voice):
    async def steps(talking):
        talking.press()
        await until(lambda: talking.recording)
        talking.cancel()

    assert talk(steps)[1:] == ([], [])
    assert voice.sent == [] and voice.microphone.closed


def test_a_microphone_that_opens_after_it_was_discarded_is_closed(voice, monkeypatch):
    opening, go_on = threading.Event(), threading.Event()

    def slowly():
        opening.set()
        go_on.wait(5)
        return voice.microphone

    monkeypatch.setattr(dictation, "open_microphone", slowly)

    async def steps(talking):
        talking.press()
        await until(opening.is_set)
        talking.cancel()
        await until(lambda: not talking.active)
        go_on.set()
        await until(lambda: voice.microphone.closed)

    talk(steps)


def test_a_recording_that_could_not_be_sent_is_kept_for_another_try(voice):
    voice.answers = [coded(SpeechError("x"), "error.voice_unreachable", provider="Flow"), "second time"]

    async def steps(talking):
        talking.press()
        await until(lambda: talking.recording)
        talking.finish()
        await until(lambda: not talking.active)
        talking.command("retry")
        await until(lambda: not talking.active)
        talking.command("retry")

    _shown, written, problems = talk(steps)
    assert written == ["second time"] and [audio for audio, _ in voice.sent] == [b"sound"] * 2
    assert t("error.voice_unreachable", provider="Flow") in problems[0] and t("voice.kept") in problems[0]
    assert problems[1:] == [t("voice.no_retry")]


def test_silence_is_not_sent_and_no_model_opens_no_microphone(voice, monkeypatch):
    voice.microphone.heard = False

    async def steps(talking):
        talking.press()
        await until(lambda: talking.recording)
        talking.finish()

    _shown, written, problems = talk(steps)
    assert not written and not voice.sent
    assert problems == [t("voice.silent_macos" if sys.platform == "darwin" else "voice.nothing")]

    def no_model(_project):
        raise coded(SpeechError("x"), "error.voice_model_missing")

    monkeypatch.setattr(dictation, "chosen_speech_model", no_model)
    monkeypatch.setattr(dictation, "open_microphone", lambda: pytest.fail("it recorded"))

    async def press(talking):
        talking.press()

    assert talk(press)[2] == [t("error.voice_model_missing")]


@pytest.mark.anyio
async def test_the_full_screen_terminal_writes_at_the_cursor_and_enter_does_not_send(voice):
    class App(WrightTUI):
        def _seed_history(self):
            pass

        def _refresh_status(self):
            pass

        def _session_loop(self):
            pass

    app = App(SimpleNamespace(renderer=TUIRenderer(), event_queue=SimpleNamespace(put_nowait=lambda _event: None)))
    async with app.run_test() as pilot:
        composer = app.query_one(MultilineComposer)
        composer.load_text("Please  now")
        composer.move_cursor((0, 7))
        await pilot.press("ctrl+@")
        await until(lambda: app._dictation.recording)
        assert "Flow" in str(app.query_one("#composer-hint").render())
        await pilot.press("enter")
        await until(lambda: not app._dictation.active)
        assert composer.text == "Please fix useReducer now"

        await pilot.press("ctrl+@")
        await until(lambda: app._dictation.recording)
        await pilot.press("escape")
        await until(lambda: not app._dictation.active)
        assert composer.text == "Please fix useReducer now" and len(voice.sent) == 1


def test_the_command_line_writes_at_the_cursor_and_enter_does_not_send(voice):
    with create_pipe_input() as keys, create_app_session(input=keys, output=DummyOutput()):
        held = []
        talking = terminal_dictation(lambda: held[0], lambda: (None, None))
        held.append(main_prompt(None, dictation=talking))

        def person():
            for ready, text in ((lambda: talking.recording, "\r"), (lambda: voice.sent and not talking.active, " now\r")):
                for _ in range(400):
                    if ready():
                        break
                    threading.Event().wait(0.005)
                keys.send_text(text)

        keys.send_text("Please \x00")
        worker = threading.Thread(target=person)
        worker.start()
        assert held[0].prompt("> ") == "Please fix useReducer now"
        worker.join()
        assert held[0].bottom_toolbar is None


def samples(audio):
    with wave.open(io.BytesIO(audio)) as file:
        assert (file.getnchannels(), file.getsampwidth(), file.getframerate()) == (1, 2, 16_000)
        return file.readframes(file.getnframes())


def test_a_device_is_recorded_as_wav_until_it_is_full(monkeypatch):
    streams = []

    class Stream:
        def __init__(self, *, callback, **options):
            self.callback, self.options, self.closed = callback, options, False
            streams.append(self)

        def start(self):
            pass

        def close(self, ignore_errors=True):
            self.closed = True

    monkeypatch.setattr(microphone, "sounddevice", SimpleNamespace(RawInputStream=Stream, PortAudioError=RuntimeError))
    recording = microphone.open_microphone({})
    streams[0].callback(b"\0\0" * 1600, 1600, None, None)
    assert not recording.heard and recording.seconds == 0.1
    streams[0].callback(b"\0\x40" * 1600, 1600, None, None)
    assert recording.heard and recording.level == 1.0
    assert samples(recording.stop()) == b"\0\0" * 1600 + b"\0\x40" * 1600
    assert streams[0].closed

    long = microphone.open_microphone({})
    streams[1].callback(b"\1\0" * 16_000 * (MAX_SECONDS + 1), 0, None, None)
    assert long.over
    assert len(samples(long.stop())) == 16_000 * 2 * MAX_SECONDS


def _without_portaudio(monkeypatch):
    class Missing:
        def __getattr__(self, _name):
            raise OSError("PortAudio library not found")

    monkeypatch.setattr(microphone, "sounddevice", Missing())
    monkeypatch.setattr(microphone.sys, "platform", "linux")


@pytest.mark.skipif(os.name == "nt", reason="arecord is a Linux program")
def test_linux_without_portaudio_records_with_arecord(tmp_path, monkeypatch):
    _without_portaudio(monkeypatch)
    program = tmp_path / "arecord"
    program.write_text("#!/bin/sh\nprintf 'abcd'\nexec sleep 30\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    recording = microphone.open_microphone({})
    deadline = time.monotonic() + 10
    while not recording.seconds and time.monotonic() < deadline:
        time.sleep(0.01)
    assert samples(recording.stop()) == b"abcd"

    program.write_text("#!/bin/sh\nexit 1\n")
    with pytest.raises(MicrophoneError) as failed:
        microphone.open_microphone({})
    assert failed.value.display_code == "error.voice_no_microphone"


def test_it_is_said_what_is_missing(monkeypatch):
    with pytest.raises(MicrophoneError) as remote:
        microphone.open_microphone({"SSH_CONNECTION": "1"})
    assert remote.value.display_code == "error.voice_remote"
    _without_portaudio(monkeypatch)
    monkeypatch.setattr(microphone.shutil, "which", lambda _name: None)
    with pytest.raises(MicrophoneError) as missing:
        microphone.open_microphone({})
    assert missing.value.display_code == "error.voice_no_recorder"

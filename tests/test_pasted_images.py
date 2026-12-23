"""Images pasted or dropped into the input line of a terminal."""

import base64
import os
import sys
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from textual.events import Paste

from tests import test_rewind_command
from tests.test_session_switching import Terminal
from tests.test_user_command import service  # noqa: F401
from wright.application.session_runtime.errors import SessionServiceError
from wright.domain.model.session import Session
from wright.infrastructure.runtime import clipboard
from wright.interfaces.cli.main_prompt import main_prompt
from wright.interfaces.pasted_images import PastedImages, dropped_images
from wright.interfaces.tui.app import WrightTUI
from wright.interfaces.tui.composer import MultilineComposer
from wright.interfaces.tui.renderer import TUIRenderer
from wright.interfaces.typed_input import send_typed

model, directory = test_rewind_command.model, test_rewind_command.directory
writes, session = test_rewind_command.writes, test_rewind_command.session
_image_commands = clipboard._image_commands  # before the fixture that protects the real clipboard


def picture(color="red", kind="PNG"):
    out = BytesIO()
    Image.new("RGB", (30, 20), color).save(out, kind)
    return out.getvalue()


def copy(monkeypatch, output: bytes):
    """Make the clipboard tool print ``output``."""
    code = f"import sys; sys.stdout.buffer.write({output!r})"
    monkeypatch.setattr(clipboard, "_image_commands", lambda _environment: [[sys.executable, "-c", code]])


@pytest.fixture
def shot(tmp_path):
    path = tmp_path / "my shot (1).png"
    path.write_bytes(picture())
    return path


def test_the_clipboard_gives_a_picture_or_a_copied_file(monkeypatch, shot):
    data = picture()
    for output, found in [
        (data, data), (b"data " + base64.b64encode(data) + b"\n", data), (f"file {shot}\n".encode(), shot),
        (b"", None), (b"\n", None), (b"data ?", None),
    ]:
        copy(monkeypatch, output)
        result = clipboard.copied_image()
        assert result == found or (output == b"data ?" and not result)


def test_which_clipboard_an_image_comes_from(monkeypatch):
    def programs(platform, name="posix", **environment):
        monkeypatch.setattr(clipboard.sys, "platform", platform)
        monkeypatch.setattr(clipboard, "os", SimpleNamespace(name=name))
        return [command[0] for command in _image_commands(environment)]

    assert programs("darwin") == ["osascript"]
    assert programs("darwin", SSH_CONNECTION="1") == []
    assert programs("win32", "nt") == ["powershell.exe"]
    assert programs("linux", WAYLAND_DISPLAY="w", DISPLAY=":0") == ["wl-paste", "xclip"]
    assert programs("linux", WSL_DISTRO_NAME="Ubuntu") == ["powershell.exe"]


def test_dropped_files_as_terminals_type_them(shot, tmp_path):
    other = tmp_path / "b.jpg"
    other.write_bytes(picture(kind="JPEG"))
    (tmp_path / "notes.txt").write_text("x")
    assert dropped_images(str(shot)) == [shot]
    assert dropped_images(shot.as_uri()) == [shot]
    assert dropped_images(f'"{shot}" "{other}"\n') == [shot, other]
    if os.name != "nt":
        escaped = str(shot).replace(" ", "\\ ").replace("(", "\\(").replace(")", "\\)")
        assert dropped_images(f"{escaped} {other} ") == [shot, other]
    for text in ("", "b.jpg", f"look at {other}", str(tmp_path / "gone.png"), str(tmp_path / "notes.txt"),
                 f'"{other}" "{tmp_path / "notes.txt"}"', "it's", "/" + "x" * 5000 + ".png", "\0.png"):
        assert dropped_images(text) == []


def test_a_message_takes_the_images_whose_markers_it_still_has(shot, tmp_path):
    images = PastedImages()
    (tmp_path / "b.png").write_bytes(picture("blue"))
    assert images.drop([shot, tmp_path / "b.png"]) == "[Image #1] [Image #2]"
    assert [name for name, _data in images.of("[Image #2] and [Image #1], again [Image #2] [Image #9]")] == ["b.png", shot.name]
    assert images.of("no marker") == []
    assert images.paste() == ""


def test_a_file_that_is_no_image_is_refused(tmp_path):
    (tmp_path / "a.png").write_text("text")
    with pytest.raises(ValueError, match="not a valid image"):
        PastedImages().drop([tmp_path / "a.png"])


def test_the_cli_sends_only_once_the_image_is_there(monkeypatch):
    copy(monkeypatch, picture())
    with create_pipe_input() as typed, create_app_session(input=typed, output=DummyOutput()):
        typed.send_text("see \x16\r")
        assert main_prompt(None, PastedImages()).prompt("> ") == "see [Image #1] "


def test_leaving_the_line_does_not_leave_enter_waiting(monkeypatch):
    copy(monkeypatch, picture())
    with create_pipe_input() as typed, create_app_session(input=typed, output=DummyOutput()):
        session = main_prompt(None, PastedImages())
        typed.send_text("\x16\x16\x03")
        with pytest.raises(KeyboardInterrupt):
            session.prompt("> ")
        for _ in range(2):
            typed.send_text("\x16\x16\r")
            assert session.prompt("> ").count("[Image #") == 2
        typed.send_text("next\r")
        assert session.prompt("> ") == "next"


def test_pasted_images_go_out_with_the_attached_ones(session, tmp_path):
    (tmp_path / "first.png").write_bytes(picture())
    [first] = session.runtime.draft_attachments.attach_paths([str(tmp_path / "first.png")])
    command = send_typed(session.service, "both", "both", [("second.png", picture("blue"))])["payload"]["command_id"]
    Terminal.wait(None, lambda: session.service.command_status(command)["status"] == "completed", "both")
    state = session.runtime.session_state
    [sent] = [record.message["attachments"] for record in state.message_records if record.message.get("attachments")]
    assert sent[0] == first.id and state.attachments[sent[1]].filename == "second.png"


def _type(images, keys, until):
    with create_pipe_input() as typed, create_app_session(input=typed, output=DummyOutput()):
        session = main_prompt(None, images)

        def send(buffer):
            if until in buffer.text:
                typed.send_text("\r")

        session.default_buffer.on_text_changed += send
        typed.send_text(keys)
        return session.prompt("> ")


def test_the_cli_takes_a_pasted_and_a_dropped_image(monkeypatch, shot):
    copy(monkeypatch, picture())
    images = PastedImages()
    assert _type(images, "see \x16", "#1]") == "see [Image #1] "
    assert _type(images, "\x1b[200~\x1b[201~", "#2]") == "[Image #2] "
    assert _type(images, f'\x1b[200~"{shot}"\x1b[201~', "#3]") == "[Image #3] "
    assert _type(images, "\x1b[200~a\r\nb\x1b[201~", "b") == "a\nb"
    assert len(images.of("[Image #1][Image #2][Image #3]")) == 3


@pytest.mark.anyio
async def test_the_tui_sends_a_pasted_image_with_the_message(monkeypatch, tmp_path, shot):
    stored, sent = [], []

    def submit(text, _command_id, **files):
        sent.append((text, files))
        return {}

    fake = SimpleNamespace(
        start=lambda: None, close=lambda **_kw: None, history=list, skills=list, session_id="s", submit=submit,
        runner=SimpleNamespace(thread=None),
        add_attachment=lambda _session, name, data: stored.append((name, data)) or {"id": f"att_{len(stored)}"},
    )
    state = Session.create("root", tmp_path)
    app = WrightTUI(SimpleNamespace(renderer=TUIRenderer(), session_state=state, resumed=False), service=fake)
    monkeypatch.setattr(app, "_refresh_status", lambda: None)
    copy(monkeypatch, picture("blue"))

    async def shows(text):
        for _ in range(200):
            await pilot.pause(0.02)
            if app.query_one(MultilineComposer).text == text:
                return
        raise AssertionError(app.query_one(MultilineComposer).text)

    async with app.run_test(size=(80, 24)) as pilot:
        composer = app.query_one(MultilineComposer)
        await pilot.press(*"see ", "ctrl+v")
        await shows("see [Image #1] ")
        app.post_message(Paste(f'"{shot}"'))
        await shows("see [Image #1] [Image #2] ")
        app.post_message(Paste("text"))
        await shows("see [Image #1] [Image #2] text")
        copy(monkeypatch, b"")
        await pilot.press("ctrl+v")
        for _ in range(100):
            await pilot.pause(0.02)
            if app._notifications:
                break
        assert len(app._notifications) == 1
        composer.set_text("only [Image #2]")
        copy(monkeypatch, picture("green"))
        await pilot.press("space", "ctrl+v", "enter")  # sent before the image is there
        for _ in range(200):
            await pilot.pause(0.02)
            if sent:
                break
    assert stored == [(shot.name, picture()), ("image.png", picture("green"))]
    assert sent == [("only [Image #2] [Image #3]", {"attachment_ids": ["att_1", "att_2"]})]


def test_a_sent_image_is_stored_with_the_session(service):  # noqa: F811
    send_typed(service, "what is [Image #1]", "c1", [("a.png", picture())])
    (record,) = service.runtime.session_state.attachments.values()
    assert (record.filename, record.width, record.height) == ("a.png", 30, 20)


def test_a_command_takes_no_images(service):  # noqa: F811
    with pytest.raises(SessionServiceError, match="takes no files"):
        send_typed(service, "!ls [Image #1]", "c1", [("a.png", picture())])
    assert not service.runtime.session_state.attachments

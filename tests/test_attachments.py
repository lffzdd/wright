import os
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

from tests.runtime_helpers import posix_only
from wright.application.session.dispatch import _dispatch_attachment_command
from wright.infrastructure.storage.attachments import (
    AttachmentError,
    AttachmentStore,
    DraftAttachments,
)
from wright.interfaces.i18n import present, set_locale


def _png_bytes(*, size: tuple[int, int] = (24, 12)) -> bytes:
    output = BytesIO()
    Image.new("RGB", size, "navy").save(output, format="PNG")
    return output.getvalue()


def test_store_validates_deduplicates_and_creates_private_thumbnail(tmp_path):
    records = {}
    store = AttachmentStore(tmp_path / "attachments", "session-a")

    first = store.register_bytes("diagram.png", _png_bytes(), records)
    records[first.id] = first
    duplicate = store.register_bytes("renamed.png", _png_bytes(), records)

    assert duplicate == first
    assert store.read_bytes(first) == _png_bytes()
    assert os.name == "nt" or store.path_for(first).stat().st_mode & 0o777 == 0o600
    assert os.name == "nt" or store.thumbnail_path_for(first).stat().st_mode & 0o777 == 0o600
    assert len(list(store.session_root.glob("att_*"))) == 2
    assert not list(store.session_root.glob(".upload-*"))


def test_store_rejects_invalid_images_and_cross_session_records(tmp_path):
    store = AttachmentStore(tmp_path / "attachments", "session-a")
    with pytest.raises(AttachmentError, match="valid image"):
        store.register_bytes("not-an-image.svg", b"<svg></svg>", {})

    record = store.register_bytes("diagram.png", _png_bytes(), {})
    other_session = AttachmentStore(tmp_path / "attachments", "session-b")
    with pytest.raises(AttachmentError, match="another session"):
        other_session.read_bytes(record)


def test_draft_detach_removes_unsubmitted_attachment(tmp_path):
    records = {}
    store = AttachmentStore(tmp_path / "attachments", "session-a")
    drafts = DraftAttachments(store, records)
    source = tmp_path / "space name.png"
    source.write_bytes(_png_bytes())

    added = drafts.attach_paths([str(source)])
    assert drafts.summaries() == added
    removed = drafts.detach("1")

    assert removed == added
    assert records == {}
    assert not store.session_root.exists()


def test_a_relative_path_starts_in_the_project_wherever_wright_was_started(tmp_path, monkeypatch):
    project, elsewhere = tmp_path / "project", tmp_path / "elsewhere"
    project.mkdir()
    elsewhere.mkdir()
    (project / "shot.png").write_bytes(_png_bytes())
    monkeypatch.chdir(elsewhere)
    drafts = DraftAttachments(AttachmentStore(tmp_path / "attachments", "session-a"), {}, project=lambda: project)
    assert [record.filename for record in drafts.attach_paths(["shot.png"])] == ["shot.png"]
    drafts.detach("all")
    assert [record.filename for record in drafts.attach_paths([str(project / "shot.png")])] == ["shot.png"]


def test_an_image_that_cannot_be_attached_says_why(tmp_path, monkeypatch):
    set_locale("zh-CN")
    drafts = DraftAttachments(AttachmentStore(tmp_path / "attachments", "session-a"), {})
    said = []
    rt = SimpleNamespace(draft_attachments=drafts, event_renderer=SimpleNamespace(
        on_system_notice=lambda text, code="", params=None: said.append(present(code, params, fallback=text))))

    def answer(command):
        assert _dispatch_attachment_command(command, rt) == (True, None)
        return said[-1]

    monkeypatch.chdir(tmp_path)
    (tmp_path / "notes.txt").write_text("text")
    (tmp_path / "big.png").write_bytes(_png_bytes())
    assert answer("/attach gone.png") == f"{tmp_path.resolve() / 'gone.png'} 不存在。"
    assert answer("/attach notes.txt") == "这不是 Wright 能读取的图片。请用 PNG、JPEG 或 WebP。"
    assert answer("/attach") == "用法：/attach 路径…"
    assert answer("/detach 3") == "没有第 3 张图片。用 /attachments 查看。"
    assert answer("/detach x") == "用法：/detach 编号，或 /detach all"
    monkeypatch.setattr("wright.infrastructure.storage.attachments.MAX_ATTACHMENT_BYTES", 10)
    assert answer("/attach big.png") == "图片超过 20 MB。"


@posix_only
def test_terminal_attachment_commands_accept_shell_escaped_paths(tmp_path):
    class Renderer:
        def __init__(self) -> None:
            self.notices: list[str] = []

        def on_system_notice(self, text: str, *, code: str = "", params: dict | None = None) -> None:
            self.notices.append(text)

    records = {}
    store = AttachmentStore(tmp_path / "attachments", "session-a")
    drafts = DraftAttachments(store, records)
    source = tmp_path / "Finder image.png"
    source.write_bytes(_png_bytes())
    renderer = Renderer()
    runtime = SimpleNamespace(draft_attachments=drafts, event_renderer=renderer)

    escaped_source = str(source).replace(" ", "\\ ")
    handled, prompt = _dispatch_attachment_command(f"/attach {escaped_source}", runtime)
    assert handled and prompt is None
    assert "Finder image.png" in renderer.notices[-1]
    handled, prompt = _dispatch_attachment_command("/send describe it", runtime)
    assert not handled and prompt == "describe it"
    assert len(drafts.consume()) == 1

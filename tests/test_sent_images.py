"""Pictures as requests carry them: no provider refuses their size or format."""

import base64
import os
from io import BytesIO

import pytest
from PIL import Image

from tests.test_read_media import _runtime
from wright.infrastructure.storage import images
from wright.infrastructure.storage.attachments import (
    AttachmentError,
    AttachmentStore,
    inspect_image,
)
from wright.infrastructure.storage.images import (
    LONG_SIDE,
    MAX_SENT_BYTES,
    data_url,
    fitted,
)
from wright.infrastructure.tools.file import read_file


def encoded(picture, kind, **options):
    out = BytesIO()
    picture.save(out, kind, **options)
    return out.getvalue()


def opened(data):
    return Image.open(BytesIO(data))


def noise(width, height, mode="RGB"):
    return Image.frombytes(mode, (width, height), os.urandom(width * height * len(mode)))


def test_a_picture_within_the_limits_is_sent_as_it_is():
    data = encoded(Image.new("RGB", (LONG_SIDE, 100)), "PNG")
    assert fitted(data, "image/png") == (data, "image/png")
    assert data_url(data, "image/png") == f"data:image/png;base64,{base64.b64encode(data).decode()}"


def test_a_large_screenshot_is_made_smaller():
    sent, kind = fitted(encoded(Image.new("RGB", (3456, 2234), "navy"), "PNG"), "image/png")
    assert kind == "image/png" and opened(sent).size == (LONG_SIDE, 1665)


def test_a_heavy_picture_becomes_a_photo_on_white():
    picture = noise(1200, 1000, "RGBA")
    picture.paste((0, 0, 0, 0), (0, 0, 400, 400))
    data = encoded(picture, "PNG")
    assert len(data) > MAX_SENT_BYTES
    sent, kind = fitted(data, "image/png")
    assert kind == "image/jpeg" and len(sent) <= MAX_SENT_BYTES
    assert min(opened(sent).getpixel((100, 100))) > 245


def test_a_photo_taken_sideways_is_turned_upright():
    picture = Image.new("RGB", (60, 40), "red")
    exif = Image.Exif()
    exif[0x0112] = 6
    sent, _kind = fitted(encoded(picture, "JPEG", exif=exif), "image/jpeg")
    assert opened(sent).size == (40, 60)
    assert opened(sent).getexif().get(0x0112, 1) == 1


def test_a_picture_is_fitted_once(monkeypatch):
    calls = []
    real = images.fitted
    monkeypatch.setattr(images, "fitted", lambda *args: calls.append(1) or real(*args))
    data = encoded(noise(20, 20), "PNG")
    assert data_url(data, "image/png") == data_url(data, "image/png")
    assert len(calls) == 1


@pytest.mark.parametrize("kind", ["GIF", "BMP", "TIFF"])
def test_other_formats_are_shown_as_png(tmp_path, kind):
    frames = [Image.new("RGB", (30, 20), color) for color in ("red", "blue")]
    options = {"save_all": True, "append_images": frames[1:]} if kind == "GIF" else {}
    data = encoded(frames[0], kind, **options)
    (tmp_path / "picture").write_bytes(data)

    result = read_file("picture", runtime=_runtime(tmp_path))
    record = AttachmentStore(tmp_path / "store", "s").register_bytes(f"a.{kind.lower()}", data, {})

    assert result.ok and result.artifacts[0].media_type == record.media_type == "image/png"
    kept = AttachmentStore(tmp_path / "store", "s").read_bytes(record)
    assert opened(kept).convert("RGB").getpixel((5, 5)) == (255, 0, 0)
    assert (record.width, record.height) == (30, 20)


def test_text_that_starts_like_a_bitmap_is_text(tmp_path):
    (tmp_path / "notes.txt").write_text("BM stands for bitmap\n", encoding="utf-8")
    assert "bitmap" in read_file("notes.txt", runtime=_runtime(tmp_path)).data["content"]


def test_a_picture_with_too_many_pixels_is_refused_before_decoding():
    data = encoded(Image.new("1", (10_000, 8_001)), "PNG")
    with pytest.raises(AttachmentError, match="80 megapixel"):
        inspect_image(BytesIO(data))

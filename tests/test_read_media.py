from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter

from tests.runtime_helpers import tool_runtime_for_session
from tests.test_attachments import _png_bytes
from wright.application.execution.services import RuntimeServices
from wright.domain.model.session import Session
from wright.infrastructure.storage.artifacts import ArtifactStore
from wright.infrastructure.tools.file import pdf, read_file


def _pdf(pages: list[str]) -> bytes:
    """Smallest valid PDF with one text line per page."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(pages)))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>")
    font = 3 + 2 * len(pages)
    for index, text in enumerate(pages):
        stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET"
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] "
            f"/Contents {4 + 2 * index} 0 R /Resources << /Font << /F1 {font} 0 R >> >> >>"
        )
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def _runtime(tmp_path, *, artifacts=True):
    services = RuntimeServices(artifact_store=ArtifactStore(tmp_path / "artifacts")) if artifacts else None
    return tool_runtime_for_session(
        Session.create("media", tmp_path), services=services, workspace_dir=tmp_path,
        tool_call_id="call_img",
    )


def test_read_registers_an_image_for_the_model(tmp_path):
    (tmp_path / "shot.png").write_bytes(_png_bytes(size=(24, 12)))

    result = read_file("shot.png", runtime=_runtime(tmp_path))

    assert result.ok
    assert result.data["media_type"] == "image/png"
    assert (result.data["width"], result.data["height"]) == (24, 12)
    (ref,) = result.artifacts
    # The provider adapter only shows images that belong to this call.
    assert ref.call_id == "call_img"
    assert ref.media_type == "image/png"


def test_read_image_without_artifact_storage_fails_cleanly(tmp_path):
    (tmp_path / "shot.png").write_bytes(_png_bytes())

    result = read_file("shot.png", runtime=_runtime(tmp_path, artifacts=False))

    assert not result.ok
    assert "not available" in result.err


def test_corrupt_image_is_rejected(tmp_path):
    (tmp_path / "bad.png").write_bytes(_png_bytes()[:-12])

    assert not read_file("bad.png", runtime=_runtime(tmp_path)).ok


def test_read_extracts_pdf_text_by_page(tmp_path):
    (tmp_path / "doc.pdf").write_bytes(_pdf(["Alpha page", "Beta page", "Gamma page"]))
    runtime = _runtime(tmp_path)

    whole = read_file("doc.pdf", runtime=runtime)
    second = read_file("doc.pdf", pages="2", runtime=runtime)

    assert whole.ok and whole.data["page_count"] == 3
    assert "--- page 1 ---\nAlpha page" in whole.data["content"]
    assert "Gamma page" in whole.data["content"]
    assert second.data["content"] == "--- page 2 ---\nBeta page"
    assert second.data["next_pages"] == "3-3"
    assert not read_file("doc.pdf", pages="3-1", runtime=runtime).ok


def test_text_files_are_still_read_as_text(tmp_path):
    (tmp_path / "a.txt").write_text("hello\n", encoding="utf-8")

    result = read_file("a.txt", runtime=_runtime(tmp_path))

    assert result.ok and result.data["content"].endswith("hello\n")
    assert not result.artifacts


LONG = "Plenty of words on this page so that the text speaks for itself"


def _numbers(result):
    return [ref.name for ref in result.artifacts]


def test_a_page_with_hardly_any_text_is_shown_as_a_picture(tmp_path):
    (tmp_path / "scan.pdf").write_bytes(_pdf([LONG, "7", LONG]))

    result = read_file("scan.pdf", runtime=_runtime(tmp_path))

    assert result.ok and result.data["pages_shown_as_images"] == [2]
    (ref,) = result.artifacts
    assert (ref.name, ref.media_type, ref.call_id) == ("scan-page-2.jpg", "image/jpeg", "call_img")
    with Image.open(tmp_path / "artifacts" / ref.storage_path) as picture:
        assert max(picture.size) == 1568


def test_pages_are_pictured_when_asked_for(tmp_path):
    (tmp_path / "doc.pdf").write_bytes(_pdf([LONG] * 10))
    runtime = _runtime(tmp_path)

    assert not read_file("doc.pdf", runtime=runtime).artifacts
    result = read_file("doc.pdf", images=True, runtime=runtime)

    assert result.data["pages_shown_as_images"] == list(range(1, 9))
    assert (result.data["pages"], result.data["next_pages"], result.data["truncated"]) == ("1-8", "9-10", True)


def test_a_long_pdf_stops_at_a_whole_page_and_says_where_to_go_on(tmp_path):
    (tmp_path / "doc.pdf").write_bytes(_pdf([LONG] * 6))
    runtime = _runtime(tmp_path)

    first = read_file("doc.pdf", max_chars=200, runtime=runtime)
    rest = read_file("doc.pdf", max_chars=1000, pages=first.data["next_pages"], runtime=runtime)

    assert (first.data["pages"], first.data["next_pages"]) == ("1-2", "3-6")
    assert first.data["content"].count(LONG) == 2
    assert rest.data["content"].count(LONG) == 4 and "next_pages" not in rest.data


def test_one_page_too_long_is_cut_and_says_so(tmp_path):
    (tmp_path / "doc.pdf").write_bytes(_pdf([LONG, LONG]))
    result = read_file("doc.pdf", max_chars=40, runtime=_runtime(tmp_path))
    assert "[page cut short" in result.data["content"]
    assert (result.data["pages"], result.data["truncated"]) == ("1-1", True)


def _locked(user_password: str) -> bytes:
    writer = PdfWriter(clone_from=PdfReader(BytesIO(_pdf([LONG, "3"]))))
    writer.encrypt(user_password, "owner", algorithm="AES-256")
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def test_a_pdf_that_only_forbids_printing_is_read(tmp_path):
    (tmp_path / "open.pdf").write_bytes(_locked(""))
    (tmp_path / "locked.pdf").write_bytes(_locked("secret"))
    runtime = _runtime(tmp_path)

    readable = read_file("open.pdf", runtime=runtime)
    locked = read_file("locked.pdf", runtime=runtime)

    assert LONG in readable.data["content"] and _numbers(readable) == ["open-page-2.jpg"]
    assert not locked.ok and "password" in locked.err


def test_slow_drawing_goes_on_and_can_be_stopped(monkeypatch):
    monkeypatch.setattr(pdf, "POLL_SECONDS", 0.001)
    checks = []
    assert set(pdf.render_pages(_pdf(["a", "b"]), [0, 1], lambda: checks.append(1))) == {0, 1}
    assert checks

    def stop():
        raise InterruptedError

    with pytest.raises(InterruptedError):
        pdf.render_pages(_pdf(["a"]), [0], stop)


def test_a_large_file_is_drawn_when_the_first_wait_is_too_short(monkeypatch):
    monkeypatch.setattr(pdf, "POLL_SECONDS", 0.001)
    monkeypatch.setattr(pdf, "RENDER_SECONDS", 20.0)
    large = _pdf(["a"]) + b"\n%" + b"x" * 3_000_000
    assert set(pdf.render_pages(large, [0], lambda: None)) == {0}


def test_text_is_returned_when_no_picture_can_be_drawn(tmp_path, monkeypatch):
    (tmp_path / "scan.pdf").write_bytes(_pdf(["7"]))
    monkeypatch.setattr(pdf, "render_pages", lambda *_args: {})
    result = read_file("scan.pdf", runtime=_runtime(tmp_path))
    assert result.ok and not result.artifacts
    assert result.data["pages_without_image"] == [1]

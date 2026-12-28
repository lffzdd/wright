import io
import json
from urllib.error import HTTPError

import pytest

from wright.application.settings import releases

URL = "https://github.com/lffzdd/wright/releases/tag/v2.0.0"
WHEEL = "https://github.com/lffzdd/wright/releases/download/v2.0.0/wright-2.0.0-py3-none-any.whl"


def _answer(monkeypatch, asked, **fields):
    def read(request, timeout):
        asked.append(request.full_url)
        return io.BytesIO(json.dumps({"tag_name": "v2.0.0", "html_url": URL, **fields}).encode())

    monkeypatch.setattr(releases, "urlopen", read)
    monkeypatch.setattr(releases, "__version__", "1.0.0")


def test_uses_the_stable_release_from_wrights_repository(monkeypatch):
    asked = []
    _answer(monkeypatch, asked, body="New things", assets=[
        {"browser_download_url": "https://elsewhere.example/wright-2.0.0-py3-none-any.whl"},
        {"browser_download_url": WHEEL, "digest": "sha256:abc"},
    ])
    found = releases.find_release()
    assert (found.version, found.url, found.notes, found.newer) == ("2.0.0", URL, "New things", True)
    assert found.wheel == f"{WHEEL}#sha256=abc"
    releases.find_release("2.0.0")
    assert asked == [
        "https://api.github.com/repos/lffzdd/wright/releases/latest",
        "https://api.github.com/repos/lffzdd/wright/releases/tags/v2.0.0",
    ]


def test_a_draft_or_a_page_elsewhere_is_no_release(monkeypatch):
    for fields in ({"draft": True}, {"prerelease": True}, {"html_url": "https://elsewhere.example/"}, {"tag_name": "nightly"}):
        _answer(monkeypatch, [], **fields)
        with pytest.raises(releases.ReleaseCheckError):
            releases.find_release()


def test_distinguishes_no_releases_from_upstream_failure(monkeypatch):
    def unavailable(code):
        def read(request, timeout):
            raise HTTPError(request.full_url, code, "test error", None, None)
        return read

    monkeypatch.setattr(releases, "urlopen", unavailable(404))
    assert releases.find_release() is None
    monkeypatch.setattr(releases, "urlopen", unavailable(503))
    with pytest.raises(releases.ReleaseCheckError, match="503"):
        releases.find_release()

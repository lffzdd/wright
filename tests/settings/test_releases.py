import io
import json
from urllib.error import HTTPError

import pytest

from wright.application.settings import releases


def test_uses_the_stable_release_from_wrights_repository(monkeypatch):
    url = "https://github.com/lffzdd/wright/releases/tag/v2.0.0"

    def read(request, timeout):
        assert request.full_url == "https://api.github.com/repos/lffzdd/wright/releases/latest"
        assert timeout == 5
        return io.BytesIO(json.dumps({"tag_name": "v2.0.0", "html_url": url}).encode())

    monkeypatch.setattr(releases, "urlopen", read)
    monkeypatch.setattr(releases, "__version__", "1.0.0")
    assert releases.check_release() == {
        "current": "1.0.0", "latest": "v2.0.0", "available": True, "url": url,
    }


def test_distinguishes_no_releases_from_upstream_failure(monkeypatch):
    def unavailable(code):
        def read(request, timeout):
            raise HTTPError(request.full_url, code, "test error", None, None)
        return read

    monkeypatch.setattr(releases, "urlopen", unavailable(404))
    assert releases.check_release()["latest"] is None
    monkeypatch.setattr(releases, "urlopen", unavailable(503))
    with pytest.raises(releases.ReleaseCheckError, match="503"):
        releases.check_release()

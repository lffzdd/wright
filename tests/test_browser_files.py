"""Files of the project as pages of the conversation's browser. No real browser."""

import http.client
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from tests.test_browser_session import Engine, run
from wright.application.browser.session import BrowserSession
from wright.application.composition.runtime import _page_files, _restore_permissions
from wright.core.paths import user_permission_settings_path
from wright.domain.model.session import Session
from wright.infrastructure.browser import FolderPages


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    for name, text in {
        "report.html": "<h1>Report</h1>", "chart one.svg": "<svg/>", "dist/index.html": "<h1>Built</h1>", "dist/assets/app.js": "run()",
        ".env": "KEY=1", "data.csv": "a,b", ".output/public/index.html": "<h1>Hidden</h1>", ".output/public/a.css": "p{}",
    }.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    (tmp_path / "secret.txt").write_text("outside")
    (root / "link.txt").symlink_to(tmp_path / "secret.txt")
    return root


@pytest.fixture
def pages(project):
    pages = FolderPages(Path.read_bytes, lambda: project, lambda: str(project))
    yield pages
    pages.close()


def get(address, path=None, host=None):
    parts = urlsplit(address)
    connection = http.client.HTTPConnection("127.0.0.1", parts.port, timeout=10)
    connection.request("GET", path or parts.path, headers={"Host": host or parts.netloc})
    answer = connection.getresponse()
    return answer.status, answer.getheader("Content-Type"), answer.read().decode()


def test_a_file_is_a_page_with_the_files_around_it(pages, project):
    address = pages.address(pages.find("chart one.svg"))
    assert get(address) == (200, "image/svg+xml", "<svg/>")
    assert pages.find((project / "chart one.svg").as_uri()) == (project / "chart one.svg").resolve()
    assert get(address, "/data.csv")[2] == "a,b"
    assert pages.find(str(project / "report.html")) == pages.find((project / "report.html").as_uri()) == (project / "report.html").resolve()


def test_a_built_site_finds_what_it_asks_from_its_top(pages):
    address = pages.address(pages.find("dist"))
    assert get(address)[2] == "<h1>Built</h1>"
    assert get(address, "/assets/app.js") == (200, "text/javascript", "run()")


def test_nothing_else_is_shown(pages, project):
    address = pages.address(pages.find("report.html"))
    for path in ("/.env", "/../secret.txt", "/%2e%2e/secret.txt", "/link.txt", "/.output/public/index.html", "/none"):
        assert get(address, path)[0] == 404, path
    port = urlsplit(address).port
    assert get(address, host=f"127.0.0.1:{port}")[0] == get(address, host=f"localhost:{port}")[0] == 404
    for named in ("", ".env", "none.html", "file:///etc/none", "file://server/report.html", "https://example.com/report.html", "a\0b"):
        assert pages.find(named) is None, named


def test_a_page_in_a_hidden_folder_comes_with_its_own_folder(pages):
    address = pages.address(pages.find(".output/public"))
    assert get(address)[2] == "<h1>Hidden</h1>" and get(address, "/a.css")[0] == 200
    assert get(address, "/report.html")[0] == get(address, "/.env")[0] == 404


def test_the_browser_reaches_the_files_and_the_model_learns_what_to_tell(pages, project):
    browser = BrowserSession(Engine, frozenset, files=pages, answers=lambda _port: True)
    assert browser.reaches_freely("report.html")
    assert not browser.decide("localhost", 80, private=True)
    result = run(browser, "browser_open", {"url": "report.html"})
    assert result.ok and str(project / "report.html") in result.data["note"]
    [(_, arguments)] = browser._engine.requests
    assert get(arguments["url"])[2] == "<h1>Report</h1>"
    assert browser.decide(urlsplit(arguments["url"]).hostname, pages.port, private=True)
    assert not browser.decide("localhost", pages.port + 1, private=True)
    with pytest.raises(ValueError, match="path of a file that exists"):
        browser.reaches_freely("none.html")
    browser.close()
    assert pages.port is None


def test_the_rules_of_the_user_apply_to_every_file(project):
    session = Session.create("pages", project)
    permissions = _restore_permissions(project, session, None)
    pages = _page_files(permissions, session)
    try:
        address = pages.address(pages.find("report.html"))
        assert get(address, "/data.csv")[0] == 200
        rules = user_permission_settings_path()
        rules.parent.mkdir(parents=True, exist_ok=True)
        rules.write_text(json.dumps({"version": 2, "permissions": {"deny": ["read(**/data.csv)"]}}))
        assert get(address, "/data.csv")[0] == 404
        with pytest.raises(PermissionError):
            pages.address(pages.find("data.csv"))
    finally:
        pages.close()

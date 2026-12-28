"""Adding documents from the settings page: files, folders and web pages, and what becomes of them."""

import io
import time
import zipfile

import httpx
import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from wright.application.composition import knowledge as composition
from wright.application.composition import settings as settings_composition
from wright.application.knowledge import IndexJobs
from wright.domain.model.knowledge import KnowledgeError
from wright.domain.model.settings import KnowledgeSettings
from wright.infrastructure.knowledge import (
    HtmlTextExtractor,
    WordTextExtractor,
    web_page,
)
from wright.interfaces.cli.knowledge import run_knowledge_command
from wright.interfaces.web.knowledge_routes import add_knowledge_routes

BASE = "/settings/knowledge"
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def word(body):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("word/document.xml", f"<w:document {W}><w:body>{body}</w:body></w:document>")
        archive.writestr("word/styles.xml", f'<w:styles {W}><w:style w:styleId="1"><w:name w:val="heading 1"/></w:style></w:styles>')
    return data.getvalue()


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "a.md").write_text("Deploy with the release script.\n", encoding="utf-8")
    return root


@pytest.fixture
def client(tmp_path, project, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(composition, "_JOBS", IndexJobs())
    app, router = FastAPI(), APIRouter()
    add_knowledge_routes(router, "/settings", Depends(lambda: None), Depends(lambda: project))
    app.include_router(router)
    return TestClient(app)


def settled(client):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        status = client.get(f"{BASE}/status").json()
        if not status["project"]["job"]["running"] and not status["everywhere"]["job"]["running"]:
            return status
        time.sleep(0.02)
    raise AssertionError("still indexing")


def upload(client, name, content, where="project"):
    return client.post(f"{BASE}/files", data={"where": where, "name": name}, files={"file": ("x", content)})


def test_the_projects_docs_are_there_and_can_be_taken_off_and_put_back(client, project):
    [docs] = client.get(f"{BASE}/status").json()["project"]["sources"]
    assert (docs["name"], docs["state"], docs["folder"]) == ("docs", "waiting", True)
    client.post(f"{BASE}/index", json={})
    [docs] = settled(client)["project"]["sources"]
    assert (docs["state"], docs["documents"]) == ("ready", 1)

    client.post(f"{BASE}/sources/remove", json={"where": "project", "id": docs["id"]})
    assert settled(client)["project"]["sources"] == []
    assert client.post(f"{BASE}/search", json={"query": "release"}).json()["hits"] == []
    assert (project / "docs" / "a.md").is_file()

    client.post(f"{BASE}/sources", json={"where": "project", "path": "docs"})
    assert [row["id"] for row in settled(client)["project"]["sources"]] == ["setting:docs"]


def test_dropped_files_are_copied_searched_and_removed(client):
    assert upload(client, "rules/refund.docx", word(
        '<w:p><w:pPr><w:pStyle w:val="1"/></w:pPr><w:r><w:t>退款</w:t></w:r></w:p><w:p><w:r><w:t>三天内到账</w:t></w:r></w:p>',
    )).status_code == 200
    upload(client, "rules/logo.bin", b"\x00\x01")
    upload(client, "shared.txt", b"Everyone uses tabs.", "everywhere")
    client.post(f"{BASE}/index", json={})
    status = settled(client)
    rules = status["project"]["sources"][-1]
    assert (rules["name"], rules["kind"], rules["state"], rules["documents"]) == ("rules", "file", "ready", 1)
    assert rules["skipped_count"] == 1
    files = client.get(f"{BASE}/sources/files", params={"where": "project", "id": rules["id"]}).json()
    assert [row["path"] for row in files["documents"]] == ["refund.docx"] and files["documents"][0]["size"] > 0
    assert files["skipped"] == [{"path": "logo.bin", "reason": "binary"}]
    assert [row["name"] for row in status["everywhere"]["sources"]] == ["shared.txt"]

    [hit] = client.post(f"{BASE}/search", json={"query": "退款多久到账"}).json()["hits"]
    assert hit["source"] == "upload:rules/refund.docx" and hit["methods"] == ["keyword"]
    assert client.post(f"{BASE}/search", json={"query": "tabs"}).json()["hits"][0]["source"] == "upload:shared.txt"

    client.post(f"{BASE}/sources/remove", json={"where": "project", "id": rules["id"]})
    assert [row["name"] for row in settled(client)["project"]["sources"]] == ["docs"]


def test_the_files_of_a_source_are_only_its_own(client, project):
    (project / "docs" / "guide").mkdir()
    (project / "docs" / "guide" / "b.md").write_text("Two.\n", encoding="utf-8")
    upload(client, "note.txt", b"Mine.")
    ask = {"where": "project", "id": "setting:docs"}
    assert client.get(f"{BASE}/sources/files", params=ask).json() == {"documents": [], "skipped": []}
    client.post(f"{BASE}/index", json={})
    settled(client)
    files = client.get(f"{BASE}/sources/files", params=ask).json()
    assert [row["path"] for row in files["documents"]] == ["a.md", "guide/b.md"] and files["skipped"] == []
    assert client.get(f"{BASE}/sources/files", params={"where": "project", "id": "path:/etc"}).status_code == 400


def test_a_folder_elsewhere_is_read_where_it_is(client, tmp_path):
    manuals = tmp_path / "manuals"
    manuals.mkdir()
    (manuals / "tea.md").write_text("Steep for four minutes.\n", encoding="utf-8")
    client.post(f"{BASE}/sources", json={"where": "everywhere", "path": str(manuals)})
    [row] = settled(client)["everywhere"]["sources"]
    assert row["state"] == "ready"
    client.post(f"{BASE}/sources/remove", json={"where": "everywhere", "id": row["id"]})
    assert settled(client)["everywhere"]["sources"] == [] and (manuals / "tea.md").is_file()


@pytest.mark.parametrize("name", ["../x.md", "/etc/x.md", ".env", "a/../../x.md", "c:x.md"])
def test_an_upload_stays_in_its_folder(client, name):
    assert upload(client, name, b"x").status_code == 400


def test_a_source_that_cannot_be_used_says_why(client):
    assert client.post(f"{BASE}/sources", json={"where": "project", "path": "nope"}).status_code == 400
    assert client.post(f"{BASE}/sources", json={"where": "project", "url": "file:///etc/passwd"}).status_code == 400
    assert client.post(f"{BASE}/sources/remove", json={"where": "project", "id": "path:/x"}).status_code == 400
    upload(client, "scan.docx", word(""))
    upload(client, "broken.docx", b"PK")
    client.post(f"{BASE}/index", json={})
    rows = {row["name"]: row for row in settled(client)["project"]["sources"]}
    assert (rows["scan.docx"]["state"], rows["scan.docx"]["reason"]) == ("problem", "no_text")
    assert rows["broken.docx"]["reason"] == "unreadable"


def test_a_web_page_is_kept_and_fetched_again(client, monkeypatch):
    pages = iter(["<title>Tea</title><main><h1>Tea</h1><p>Steep four minutes</p></main>", "<title>Tea 2</title><p>Steep five</p>"])
    monkeypatch.setattr(composition, "fetch_page", lambda url: web_page.fetch_page(url, transport=httpx.MockTransport(
        lambda request: httpx.Response(200, html=next(pages)),
    )))
    added = {"where": "project", "url": "example.com/tea#top"}
    client.post(f"{BASE}/sources", json=added)
    row = settled(client)["project"]["sources"][-1]
    assert (row["name"], row["url"], row["state"]) == ("Tea", "https://example.com/tea", "ready")
    assert client.post(f"{BASE}/search", json={"query": "steep"}).json()["hits"][0]["source"] == "https://example.com/tea"
    client.post(f"{BASE}/sources", json=added)
    assert [item["name"] for item in settled(client)["project"]["sources"]] == ["docs", "Tea 2"]


def _fetch(handler, url="https://example.com/a"):
    return web_page.fetch_page(url, transport=httpx.MockTransport(handler))


def test_a_site_may_not_send_wright_to_a_private_address():
    with pytest.raises(KnowledgeError):
        _fetch(lambda request: httpx.Response(302, headers={"location": "http://127.0.0.1/admin"}))


@pytest.mark.parametrize(("response", "code"), [
    (httpx.Response(404), "error.knowledge_fetch"),
    (httpx.Response(200, html="<script>render()</script>"), "error.knowledge_page_empty"),
    (httpx.Response(200, content=b"\x00\x01", headers={"content-type": "image/png"}), "error.knowledge_page_type"),
])
def test_a_page_that_cannot_be_used_says_why(response, code):
    with pytest.raises(KnowledgeError) as caught:
        _fetch(lambda request: response)
    assert caught.value.display_code == code


def test_word_keeps_headings_lists_and_tables():
    text = WordTextExtractor().extract(word(
        '<w:p><w:pPr><w:pStyle w:val="1"/></w:pPr><w:r><w:t>Title</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:numPr/></w:pPr><w:r><w:t>one</w:t><w:tab/><w:t>two</w:t></w:r></w:p>'
        '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc></w:tr></w:tbl>',
    ))
    assert text == "# Title\n\n- one\ttwo\n\na | b"


def test_a_page_in_another_encoding_is_read():
    html = '<meta charset="gbk"><p>退款规则</p>'
    assert HtmlTextExtractor().extract(html.encode("gbk")) == HtmlTextExtractor().extract(html.encode()) == "退款规则"


def test_the_library_reads_the_settings_of_the_project(client, project):
    assert settings_composition.knowledge_library(project).status()["enabled"] is False


def test_the_command_line_adds_lists_and_searches(client, project, monkeypatch, capsys):
    monkeypatch.chdir(project)
    (project / "rules.txt").write_text("Refunds take three days.\n", encoding="utf-8")
    assert run_knowledge_command(["add", "rules.txt"]) == 0
    assert "rules.txt  1 documents" in capsys.readouterr().out
    assert run_knowledge_command(["search", "refund", "days"]) == 0
    assert "rules.txt:1\n  Refunds take" in capsys.readouterr().out
    assert run_knowledge_command(["remove", "rules.txt"]) == 0
    assert "rules.txt" not in capsys.readouterr().out
    assert run_knowledge_command(["remove", "rules.txt"]) == 1


def test_without_a_project_only_the_shared_library_is_searched(tmp_path, project, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(composition, "_JOBS", IndexJobs())
    monkeypatch.chdir(project)
    library = composition.KnowledgeLibrary(KnowledgeSettings(), None)
    library.add_file("notes.md", b"Release notes for everyone.\n", everywhere=True)
    library.refresh()
    assert [hit["source"] for hit in library.search("release")["hits"]] == ["upload:notes.md"]

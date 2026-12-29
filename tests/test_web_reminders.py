"""The reminders of every listed project over the local API."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from wright.application.composition.stores import open_autonomy_store
from wright.domain.model.scheduling import PROJECT_SOURCE, TriggerSpec
from wright.interfaces.i18n import set_locale
from wright.interfaces.web.reminders import create_reminder_router, reminder_notices


@pytest.fixture
def console(tmp_path):
    set_locale("en")
    roots = [tmp_path / name for name in ("shop", "blog", "empty")]
    for root in roots:
        root.mkdir()
    listed = [{"project_id": root.name, "name": root.name, "root": str(root), "exists": True} for root in roots]
    listed.append({"project_id": "gone", "name": "gone", "root": str(tmp_path / "gone"), "exists": False})
    manager = SimpleNamespace(workspaces=lambda: {"projects": listed})
    app = FastAPI()
    app.include_router(create_reminder_router(manager, lambda _request: None))
    return SimpleNamespace(manager=manager, client=TestClient(app), roots=roots)


def _due(root, text, ago, session=PROJECT_SOURCE):
    store = open_autonomy_store(root, session)
    try:
        store.create_job(name=text, prompt=text, trigger=TriggerSpec("once", run_at=time.time() - ago), action="notify")
        store.materialize_due()
    finally:
        store.close()


def test_a_page_sees_those_of_every_project_and_answers_them(console):
    shop, blog, _empty = console.roots
    _due(shop, "push", 10)
    _due(blog, "write", 20)
    rows = console.client.get("/api/v1/reminders").json()
    assert [(row["project"], row["text"]) for row in rows] == [("blog", "write"), ("shop", "push")]
    address = f"/api/v1/reminders/blog/{rows[0]['run_id']}"
    assert console.client.post(address, json={}).json() == {"answered": True}
    assert [row["text"] for row in console.client.get("/api/v1/reminders").json()] == ["push"]
    assert console.client.post(address, json={"again_at": 5}).status_code == 400
    assert console.client.post("/api/v1/reminders/blog/unknown", json={}).status_code == 404
    assert console.client.post("/api/v1/reminders/nowhere/x", json={}).status_code == 404


def test_a_phone_is_told_when_it_was_meant_for_if_it_comes_late(console):
    _due(console.roots[0], "push", 5, session="talk")
    _due(console.roots[1], "write", 4000)
    push, write = reminder_notices(console.manager, "phone")
    assert (push["title"], push["session"]) == ("⏰ push", "talk")
    assert push["body"].endswith(" · shop") and not push["body"].startswith("Was due")
    assert write["body"].startswith("Was due: ") and write["session"] == ""
    assert push["tag"] != write["tag"]
    assert reminder_notices(console.manager, "phone") == []

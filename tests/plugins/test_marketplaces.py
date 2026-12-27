"""Browsing lists of plugins, and installing from them."""

import json
import time

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from wright.infrastructure.config.plugin_list import plugins_dir
from wright.infrastructure.storage import marketplaces
from wright.infrastructure.storage.marketplaces import MarketplaceStore
from wright.interfaces.cli.plugins import run_plugin_command
from wright.interfaces.web.plugin_routes import add_plugin_routes

URL = "/settings/plugins"
MARKETS = "/settings/marketplaces"


@pytest.fixture
def market(home, make, commit, tmp_path):
    """A repository that lists one plugin of its own, one in another repository and one Wright cannot get."""
    root = tmp_path / "market"
    outside = commit(make("outside"))
    make("inside", root=root / "plugins" / "inside")

    def write(**changes):
        listing = {"name": "team", "plugins": [
            {"name": "inside", "source": "./plugins/inside", "description": "Of the list", "category": "Testing",
             "homepage": "javascript:alert(1)", "author": {"name": "Ann"}},
            {"name": "outside", "source": {"source": "url", "url": outside}, "homepage": "https://example.test"},
            {"name": "package", "source": {"source": "npm", "package": "x"}},
        ], **changes}
        (root / ".claude-plugin").mkdir(exist_ok=True)
        (root / ".claude-plugin" / "marketplace.json").write_text(json.dumps(listing))
        return commit(root)

    return write


@pytest.fixture
def client(home):
    app, router = FastAPI(), APIRouter()
    add_plugin_routes(router, Depends(lambda: None))
    app.include_router(router)
    return TestClient(app)


def _named(client, name="team"):
    return next(row for row in client.get(MARKETS).json()["marketplaces"] if row["name"] == name)


def test_the_official_list_is_there_before_anything_was_downloaded(client):
    [row] = client.get(MARKETS).json()["marketplaces"]
    assert row["official"] and row["stale"] and row["updated"] is None and row["plugins"] == []
    assert client.delete(f"{MARKETS}/{row['name']}").json() == {"marketplaces": []}
    assert client.get(MARKETS).json() == {"marketplaces": []}


def test_a_list_shows_what_it_offers(client, market):
    assert client.post(MARKETS, json={"source": market()}).status_code == 200
    row = _named(client)
    assert not row["official"] and not row["stale"]
    inside, outside, package = row["plugins"]
    assert (inside["category"], inside["author"], inside["installed"]) == ("testing", "Ann", False)
    # Only addresses of web pages become links.
    assert inside["homepage"] == "" and outside["homepage"] == "https://example.test"
    assert [item["unavailable"] for item in row["plugins"]] == ["", "", "npm"] and package["title"] == "package"
    again = client.post(MARKETS, json={"source": row["source"]})
    assert again.status_code == 400 and again.json()["detail"]["code"] == "error.marketplace_added"


@pytest.mark.parametrize("name", ["inside", "outside"])
def test_a_plugin_is_looked_at_then_installed(client, market, name):
    source = market()
    client.post(MARKETS, json={"source": source})
    seen = client.post(f"{URL}/preview", json={"source": source, "name": name}).json()["plugin"]
    assert seen["skills"] == [f"{name}:notes"] and client.get(URL).json() == {"plugins": []}
    assert client.post(URL, json={"source": source, "name": name}).json()["status"] == "installed"
    assert {row["name"]: row["installed"] for row in _named(client)["plugins"]}[name] is True
    # Nothing of the downloads is left behind.
    assert not list(plugins_dir().glob(".fetch-*"))


def test_parts_that_do_not_work_here_are_shown_before_installing(client, make):
    root = str(make(**{".claude-plugin/plugin.json": {"name": "release", "outputStyles": "./styles"}}))
    asked = client.post(URL, json={"source": root}).json()
    assert asked["status"] == "confirm" and asked["programs"] == [] and "output styles" in asked["plugin"]["problems"][0]
    assert client.get(URL).json() == {"plugins": []}
    assert client.post(URL, json={"source": root, "seen": True}).json()["status"] == "installed"


def test_an_update_sees_the_newest_list_and_an_old_copy_will_do_without_a_network(client, market, make, commit, tmp_path, monkeypatch):
    now = time.time()  # not when the file was loaded: a long run gets here much later
    source = market()
    client.post(MARKETS, json={"source": source})
    client.post(URL, json={"source": source, "name": "inside"})
    root = tmp_path / "market"
    make("inside", root=root / "plugins" / "inside", **{".claude-plugin/plugin.json": {"name": "inside", "version": "2.0"}})
    commit(root)
    monkeypatch.setattr(time, "time", (now + 120).__float__)
    done = client.post(f"{URL}/inside/update", json={}).json()
    assert done["status"] == "updated" and done["plugin"]["version"] == "2.0"
    monkeypatch.setattr(time, "time", (now + 90_000).__float__)
    root.rename(tmp_path / "gone")
    assert _named(client)["stale"] and client.post(f"{MARKETS}/team/refresh").status_code == 400
    assert client.post(f"{URL}/preview", json={"source": source, "name": "inside"}).json()["plugin"]["version"] == "2.0"


def test_a_folder_is_read_where_it_is(client, market, tmp_path):
    market()
    client.post(MARKETS, json={"source": str(tmp_path / "market")})
    market(plugins=[])
    row = _named(client)
    assert row["folder"] and not row["stale"] and row["plugins"] == []


@pytest.mark.parametrize("name", ["../up", "a/b", "", 3, "claude-plugins-official"])
def test_names_that_mislead_or_leave_the_folder_are_refused(client, market, name):
    assert client.post(MARKETS, json={"source": market(name=name)}).status_code == 400
    assert [row["name"] for row in client.get(MARKETS).json()["marketplaces"]] == ["claude-plugins-official"]


def test_a_single_plugin_is_not_a_marketplace(client, make, commit):
    answer = client.post(MARKETS, json={"source": commit(make())})
    assert answer.status_code == 400 and answer.json()["detail"]["code"] == "error.marketplace_none"


def test_popularity_comes_with_the_official_list_and_is_not_needed(home, monkeypatch):
    store = MarketplaceStore()

    class Answer:
        def raise_for_status(self):
            pass

        def json(self):
            return {"plugins": [{"plugin": "a@claude-plugins-official", "unique_installs": 7}, {"plugin": "b@other", "unique_installs": 9}]}

    def write(url, ref, target):
        (target / ".claude-plugin").mkdir(parents=True)
        (target / ".claude-plugin" / "marketplace.json").write_text('{"name": "claude-plugins-official", "plugins": [{"name": "a"}]}')
        return "abc"

    monkeypatch.setattr(marketplaces, "download", write)
    monkeypatch.setattr(marketplaces.httpx, "get", lambda *_, **__: Answer())
    assert store.install_counts(store.refresh("claude-plugins-official")) == {"a": 7}
    monkeypatch.setattr(Answer, "json", lambda self: {"other": 1})
    assert store.entries(store.refresh("claude-plugins-official")) == [{"name": "a"}]


def test_the_command_line_searches_and_installs_by_name(home, market, capsys):
    assert run_plugin_command(["marketplace", "remove", "claude-plugins-official"]) == 0
    assert run_plugin_command(["marketplace", "add", market()]) == 0
    capsys.readouterr()
    assert run_plugin_command(["search", "of", "LIST"]) == 0
    assert capsys.readouterr().out == "inside@team\n  Of the list\n"
    assert run_plugin_command(["install", "inside"]) == 0 and run_plugin_command(["install", "outside@team"]) == 0
    assert run_plugin_command(["install", "missing"]) == 1
    capsys.readouterr()
    run_plugin_command(["search", "list"])
    assert "inside@team  (installed)" in capsys.readouterr().out


@pytest.mark.parametrize("origin", [{"source": []}, {"source": {"a": 1}}, {"source": "github", "repo": ["x"]}])
def test_a_malformed_entry_does_not_hide_the_others(client, market, origin):
    client.post(MARKETS, json={"source": market(plugins=[
        {"name": "broken", "source": origin}, {"name": "inside", "source": "./plugins/inside"}])})
    broken, inside = _named(client)["plugins"]
    assert broken["unavailable"] and not inside["unavailable"]


def test_a_name_that_is_new_in_the_list_is_found_once_the_copy_is_old(client, market, make, tmp_path, monkeypatch):
    now = time.time()
    client.post(MARKETS, json={"source": market()})
    make("later", root=tmp_path / "market" / "plugins" / "later")
    market(plugins=[{"name": "later", "source": "./plugins/later"}])
    monkeypatch.setattr(time, "time", (now + 90_000).__float__)
    assert client.post(f"{URL}/preview", json={"source": "later@team"}).json()["plugin"]["name"] == "later"
    # Without a network the old copy still does.
    monkeypatch.setattr(time, "time", (now + 190_000).__float__)
    (tmp_path / "market").rename(tmp_path / "gone")
    assert client.post(f"{URL}/preview", json={"source": "later@team"}).json()["plugin"]["name"] == "later"

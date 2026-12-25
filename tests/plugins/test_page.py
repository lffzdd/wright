"""The plugin routes of the settings page. A question is an answer, not an error."""

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from wright.interfaces.web.plugin_routes import add_plugin_routes

URL = "/settings/plugins"
HOOKS = {"hooks/hooks.json": {"hooks": {"pre_tool_use": [{"command": ["check"]}]}}}


@pytest.fixture
def client(home):
    app, router = FastAPI(), APIRouter()
    add_plugin_routes(router, Depends(lambda: None))
    app.include_router(router)
    return TestClient(app)


def test_install_switch_and_remove(client, make):
    root = str(make())
    done = client.post(URL, json={"source": root}).json()
    assert done["status"] == "installed" and [row["name"] for row in done["plugins"]] == ["release"]
    assert client.put(f"{URL}/release", json={"enabled": False}).json()["plugins"][0]["enabled"] is False
    again = client.post(URL, json={"source": root})
    assert again.status_code == 400 and again.json()["detail"]["code"] == "error.plugin_installed"
    assert client.delete(f"{URL}/release").json() == {"plugins": []}
    assert client.delete(f"{URL}/release").status_code == 400


def test_only_the_programs_that_were_agreed_to_get_in(client, make, commit):
    root = make(**HOOKS)
    address = commit(root)
    asked = client.post(URL, json={"source": address}).json()
    assert asked["status"] == "confirm" and asked["programs"] == ["hook pre_tool_use: check"]
    # The repository changed between the question and the answer.
    make(**{"hooks/hooks.json": {"hooks": {"pre_tool_use": [{"command": ["other"]}]}}})
    commit(root)
    again = client.post(URL, json={"source": address, "agreed": asked["programs"]}).json()
    assert again["status"] == "confirm" and client.get(URL).json() == {"plugins": []}
    assert client.post(URL, json={"source": address, "agreed": again["programs"]}).json()["status"] == "installed"
    assert client.post(f"{URL}/release/update", json={}).json() == {"status": "current"}


def test_a_source_with_several_plugins_asks_which(client, make, tmp_path):
    market = tmp_path / "market"
    for name in ("one", "two"):
        make(name, root=market / name)
    (market / ".claude-plugin").mkdir()
    (market / ".claude-plugin" / "marketplace.json").write_text(
        '{"plugins": [{"name": "one", "source": "./one"}, {"name": "two", "source": "./two"}]}')
    assert client.post(URL, json={"source": str(market)}).json() == {"status": "choose", "names": ["one", "two"]}
    assert client.post(URL, json={"source": str(market), "name": "two"}).json()["plugin"]["name"] == "two"

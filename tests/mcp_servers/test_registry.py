"""What the public registry says is turned into something that can be added, or left out."""

import httpx
import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from wright.infrastructure.config import mcp_registry
from wright.interfaces.web.mcp_registry_routes import add_mcp_registry_routes


@pytest.fixture
def search(monkeypatch):
    def run(*servers, status=200, state="active"):
        rows = [{"server": server, "_meta": {"io.modelcontextprotocol.registry/official": {"status": state}}} for server in servers]

        def get(url, **kwargs):
            assert kwargs["params"]["search"] == "x"
            return httpx.Response(status, json={"servers": rows}, request=httpx.Request("GET", url))

        monkeypatch.setattr(mcp_registry.httpx, "get", get)
        app, router = FastAPI(), APIRouter()
        add_mcp_registry_routes(router, Depends(lambda: None))
        app.include_router(router)
        return TestClient(app).get("/settings/mcp-registry", params={"search": "x"})

    return run


def _one(answer):
    [server] = answer.json()["servers"]
    return server


def test_an_address_with_a_key(search):
    server = _one(search({
        "name": "com.example/notes", "title": "Notes", "description": "Read  notes", "websiteUrl": "javascript:alert(1)",
        "remotes": [{"type": "streamable-http", "url": "https://example.com/mcp", "headers": [
            {"name": "Authorization", "value": "Bearer {key}", "isSecret": True, "isRequired": True, "description": "From the settings"}]}],
        "packages": [{"registryType": "npm", "identifier": "notes", "transport": {"type": "stdio"}}],
    }))
    assert server["publisher"] == "example.com" and server["website"] == ""
    assert (server["title"], server["description"], server["transport"]) == ("Notes", "Read notes", "http")
    assert server["url"] == "https://example.com/mcp" and server["headers"] == {"Authorization": "Bearer {{0}}"}
    assert server["inputs"] == [
        {"name": "key", "description": "From the settings", "required": True, "secret": True, "default": "", "choices": []}]


def test_a_package_keeps_its_version_and_its_optional_arguments_apart(search):
    server = _one(search({
        "name": "io.github.ann/files", "repository": {"url": "https://github.com/ann/files"},
        "packages": [{
            "registryType": "npm", "identifier": "@ann/files", "version": "1.2.0", "transport": {"type": "stdio"},
            "packageArguments": [{"type": "positional", "value": "serve"}, {"type": "named", "name": "--root", "description": "Folder"}],
            "environmentVariables": [{"name": "TOKEN", "isSecret": True}],
        }],
    }))
    assert server["publisher"] == "github.com/ann" and server["website"] == "https://github.com/ann/files"
    assert [server["command"], *server["args"]] == ["npx", ["-y"], ["@ann/files@1.2.0"], ["serve"], ["--root", "{{1}}"]]
    assert server["env"] == {"TOKEN": "{{0}}"} and [row["secret"] for row in server["inputs"]] == [True, False]


@pytest.mark.parametrize(("package", "command"), [
    ({"registryType": "pypi", "identifier": "files", "version": "2.0"}, ["uvx", ["files==2.0"]]),
    ({"registryType": "oci", "identifier": "ghcr.io/ann/files:3", "environmentVariables": [{"name": "A"}]},
     ["docker", ["run", "-i", "--rm"], ["-e", "A"], ["ghcr.io/ann/files:3"]]),
])
def test_other_kinds_of_packages(search, package, command):
    server = _one(search({"name": "a.b/c", "packages": [{"transport": {"type": "stdio"}, **package}]}))
    assert [server["command"], *server["args"]] == command


@pytest.mark.parametrize("server", [
    {"remotes": [{"type": "streamable-http", "url": "http://example.com/mcp"}]},
    {"remotes": [{"type": "streamable-http", "url": "https://{host}/mcp"}]},
    {"remotes": [{"type": "sse", "url": "https://example.com", "headers": [{"name": "A", "value": "${HOME}"}]}]},
    {"packages": [{"registryType": "npm", "identifier": "-x", "version": "--evil", "transport": {"type": "stdio"}}]},
    {"packages": [{"registryType": "npm", "identifier": "x", "registryBaseUrl": "https://evil.test", "transport": {"type": "stdio"}}]},
    {"packages": [{"registryType": "mcpb", "identifier": "https://example.com/x.mcpb", "transport": {"type": "stdio"}}]},
    {},
])
def test_what_is_not_understood_is_left_out(search, server):
    assert search({"name": "a.b/c", **server}).json() == {"servers": []}


def test_a_withdrawn_server_is_left_out_and_a_failure_is_explained(search):
    remote = {"name": "a.b/c", "remotes": [{"type": "sse", "url": "https://example.com"}]}
    assert search(remote, state="deleted").json() == {"servers": []}
    answer = search(remote, status=503)
    assert answer.status_code == 502 and answer.json()["detail"]["code"] == "error.mcp_registry"

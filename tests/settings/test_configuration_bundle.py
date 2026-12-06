import json

import pytest

from wright.core.paths import user_mcp_config_path, user_settings_path
from wright.infrastructure.config.bundle import ConfigBundle
from wright.infrastructure.config.permission_store import (
    default_settings_path,
    load_permission_settings,
)


def test_export_excludes_mcp_credentials_and_keeps_unchanged_local_values():
    path = user_mcp_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"mcpServers": {
        "origin": {"type": "http", "url": "https://example.test/mcp", "headers": {"Authorization": "opaque-test-value"}},
    }}))
    bundle = ConfigBundle(None)
    document = bundle.export(["mcp"])
    exported = document["categories"]["mcp"]["user"]["mcpServers"]["origin"]
    assert exported == {"type": "http", "url": "https://example.test/mcp"}
    assert bundle.apply(["mcp"], document)["files"] == []
    exported["url"] = "https://other.test/mcp"
    preview = bundle.apply(["mcp"], document)
    assert preview["changes"] == [{
        "path": str(path.resolve()), "keys": ["mcpServers.origin.headers", "mcpServers.origin.url"],
    }]
    assert "opaque-test-value" not in json.dumps(preview)
    bundle.apply(["mcp"], document, preview["revision"])
    assert "headers" not in json.loads(path.read_text())["mcpServers"]["origin"]


def test_bundle_refuses_changed_files_since_preview():
    path = user_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"ui":{"send_key":"mod"}}')
    bundle = ConfigBundle(None)
    preview = bundle.apply(["settings"], None)
    path.write_text('{"ui":{"send_key":"enter"}}')
    with pytest.raises(ValueError, match="Preview"):
        bundle.apply(["settings"], None, preview["revision"])
    assert json.loads(path.read_text())["ui"]["send_key"] == "enter"


def test_permission_reset_restores_packaged_rules():
    packaged = load_permission_settings()
    assert packaged.ask
    path = default_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"version":2,"mode":"auto_edit","permissions":{"ask":[]}}')

    bundle = ConfigBundle(None)
    preview = bundle.apply(["permissions"], None)
    bundle.apply(["permissions"], None, preview["revision"])

    restored = load_permission_settings()
    assert restored.mode == packaged.mode
    assert restored.ask == packaged.ask
    assert restored.deny == packaged.deny


def test_preferences_import_the_turn_steps_view_and_refuse_unknown_ones():
    bundle = ConfigBundle(None)
    document = bundle.export(["preferences"])
    document["categories"]["preferences"]["user"] = {"turn_steps": "expand"}
    preview = bundle.apply(["preferences"], document)
    bundle.apply(["preferences"], document, preview["revision"])
    assert bundle.export(["preferences"])["categories"]["preferences"]["user"]["turn_steps"] == "expand"

    document["categories"]["preferences"]["user"] = {"turn_steps": "hide"}
    with pytest.raises(ValueError, match="turn steps"):
        bundle.apply(["preferences"], document)

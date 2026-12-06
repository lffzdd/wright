import pytest

from wright.application.settings.config_files import (
    READ_LIMIT,
    ConfigFileError,
    ConfigFiles,
    UnknownConfigFile,
    mask_env,
)
from wright.domain.gateway.file_opener import FileOpenError


class FakeOpener:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def open_text(self, path):
        if self.fail:
            raise FileOpenError("no desktop")
        self.calls.append(("text", path))

    def show_folder(self, path):
        self.calls.append(("folder", path))


def test_env_values_are_masked_but_names_and_comments_stay():
    text = "# keys\nOPENAI_API_KEY=sk-abcdefghijklmnop1234\nexport SHORT='abc'\nEMPTY=\n\nnot an assignment\n"
    assert mask_env(text) == (
        "# keys\nOPENAI_API_KEY=••••••••1234\nexport SHORT=••••••••\nEMPTY=\n\nnot an assignment\n"
    )


def test_reads_by_name_masks_keys_and_refuses_other_names(tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text('{"llm": {}}')
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=sk-ant-0123456789wxyz\n")
    files = ConfigFiles({"settings": settings, "keys": env, "project_mcp": None}, FakeOpener())

    assert files.read("settings") == {
        "key": "settings", "path": str(settings), "exists": True, "masked": False,
        "text": '{"llm": {}}', "truncated": False,
    }
    keys = files.read("keys")
    assert keys["masked"] is True
    assert "0123456789" not in keys["text"] and keys["text"].endswith("wxyz\n")
    with pytest.raises(UnknownConfigFile):
        files.read("project_mcp")  # no project: not listed
    with pytest.raises(UnknownConfigFile):
        files.read("../../etc/passwd")


def test_large_and_missing_files(tmp_path):
    big = tmp_path / "big.json"
    big.write_text("x" * (READ_LIMIT + 10))
    files = ConfigFiles({"settings": big, "mcp": tmp_path / "nope" / "mcp.json"}, FakeOpener())
    read = files.read("settings")
    assert read["truncated"] is True and len(read["text"]) == READ_LIMIT
    assert files.read("mcp") == {
        "key": "mcp", "path": str(tmp_path / "nope" / "mcp.json"), "exists": False, "masked": False,
        "text": "", "truncated": False,
    }


def test_open_uses_the_editor_or_the_nearest_existing_folder(tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text("{}")
    opener = FakeOpener()
    files = ConfigFiles({"settings": settings, "mcp": tmp_path / "a" / "b" / "mcp.json"}, opener)

    assert files.open("settings") == {"key": "settings", "opened": "file"}
    assert files.open("mcp") == {"key": "mcp", "opened": "folder", "folder": str(tmp_path)}
    assert opener.calls == [("text", settings), ("folder", tmp_path)]

    with pytest.raises(ConfigFileError, match="no desktop"):
        ConfigFiles({"settings": settings}, FakeOpener(fail=True)).open("settings")

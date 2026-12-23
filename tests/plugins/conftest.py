import json
import os
import shutil
import subprocess

import pytest

SKILL = "---\nname: notes\ndescription: Write release notes\n---\nRead ${CLAUDE_PLUGIN_ROOT}/style.md first.\n"
AGENT = "---\nname: counter\ndescription: Counts: files, and folders\ntools: Glob, WebSearch, NotebookEdit\nmodel: haiku\ncolor: red\n---\nCount them.\n"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture
def make(tmp_path):
    """Write a plugin's folder. ``files`` are texts, or values for JSON files."""

    def plugin(name="release", root=None, **files):
        root = root or tmp_path / "sources" / name
        content = {".claude-plugin/plugin.json": {"name": name, "version": "1.0"}, "skills/notes/SKILL.md": SKILL, **files}
        for path, text in content.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8")
        return root

    return plugin


@pytest.fixture
def commit(tmp_path):
    """Make a folder a repository, or add what changed in it, and return its address."""
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    environment = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}

    def save(root):
        for command in (["init", "-q"], ["add", "-A"], ["-c", "user.name=T", "-c", "user.email=t@example.test", "commit", "-qm", "x"]):
            subprocess.run(["git", *command], cwd=root, env=environment, check=True, capture_output=True)
        return root.as_uri()

    return save

"""Which commands are said to install or change packages."""

from __future__ import annotations

import pytest

from wright.infrastructure.tools.command.permissions import (
    describe_execute_command_access,
)


def _flagged(command: str) -> bool:
    return "package_manager" in describe_execute_command_access({"command": command}).risk_flags


@pytest.mark.parametrize("command", [
    "npm install", "npm i left-pad", "npm --prefix web ci", "yarn", "pnpm add -D vitest", "cd web && npm install && npm test",
    "pip install -r requirements.txt", "python -m pip install rich", "uv pip install rich", "uv sync", "sudo apt-get install jq",
    "CI=1 npm ci", "echo hi; brew install jq", "cargo add serde", "/usr/local/bin/npm update",
])
def test_installing_is_a_change_of_packages(command):
    assert _flagged(command)


@pytest.mark.parametrize("command", [
    "npm test", "npm run build", "npm run install-hooks", "npm run link", "uv run pytest -q", "cargo build --release", "cargo test add",
    "yarn build", "pnpm exec vitest run", "npm ls", "echo npm install", "grep -r install package.json", "poetry run python app.py",
])
def test_running_what_the_project_has_is_not(command):
    assert not _flagged(command)

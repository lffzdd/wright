"""``acceptEdits``, the shipped mode, runs offline sandbox commands without asking."""

import sys

import pytest

from wright.domain.model.tool import ToolCall
from wright.domain.policy.permission.resolver import (
    PermissionPolicy,
    PermissionResolver,
)
from wright.domain.policy.permission.scope import AccessScope
from wright.domain.policy.permission.settings import (
    MatchContext,
    PermissionRule,
    PermissionSettings,
)
from wright.domain.policy.permission.types import InvocationIdentity, ToolAccess
from wright.infrastructure.config.permission_store import (
    FilePermissionRepository,
    packaged_permission_document,
)
from wright.infrastructure.runtime import LocalExecutionBackend
from wright.infrastructure.tools.command import execute_command_tool


def decide(operations=("shell",), mode="acceptEdits", subject="make build", in_scope=True, execution_mode="sandbox",
           settings=None, interaction="agent"):
    return PermissionPolicy(settings or PermissionSettings(mode=mode)).evaluate(
        ToolAccess(frozenset(operations)), tool_name="shell", subject=subject, in_scope=in_scope,
        context=MatchContext(execution_mode=execution_mode), interaction_mode=interaction, permission_mode=mode,
    )


def test_a_sandboxed_command_runs():
    decision, _reason, source, code, _params = decide()
    assert (decision, source, code) == ("allow", "mode", "permission.sandboxed_command")


@pytest.mark.parametrize("changes", [
    {"mode": "default"},
    {"mode": "auto"},  # its reviewer reads the command first
    {"execution_mode": "host"},
    {"in_scope": False},
    {"operations": ("shell", "network")},
    {"operations": ("shell", "persistent_write")},
])
def test_everything_else_still_asks(changes):
    assert decide(**changes)[0] == "ask"


@pytest.mark.parametrize("interaction", ["plan", "ask"])
def test_read_only_modes_still_refuse(interaction):
    assert decide(interaction=interaction)[0] == "deny"


def test_the_shipped_mode_and_a_file_that_names_none():
    assert packaged_permission_document()["mode"] == "acceptEdits"
    assert PermissionSettings.from_dict({"version": 2}).mode == "default"


# PowerShell commands are not taken apart, so there every ``rm`` is a question.
_DELETES = "ask" if sys.platform == "win32" else "allow"


@pytest.mark.parametrize(("command", "decision"), [
    ("make build", "allow"),
    ("rm -rf build", _DELETES),
    ("make && rm -rf build", _DELETES),
    ("sudo make install", "ask"),
    ("git push origin main", "ask"),
    ("rm -rf /", "deny"),
])
def test_a_new_installation(tmp_path, command, decision):
    settings, _protected = FilePermissionRepository(tmp_path).read()
    prepared = PermissionResolver(PermissionPolicy(settings)).prepare(
        ToolCall("shell", {"command": command}, "c"), execute_command_tool,
        backend=LocalExecutionBackend(tmp_path, lambda: tmp_path), scope=AccessScope(tmp_path), identity=InvocationIdentity("s"),
    )
    assert prepared.decision == decision


@pytest.fixture
def decision_for(tmp_path):
    """What a new installation answers, or one with a few rules of the user's own."""
    def decide_for(command, *, ask=(), deny=(), mode="acceptEdits", execution_mode="sandbox"):
        settings, _protected = FilePermissionRepository(tmp_path).read()
        for effect, rules in (("ask", ask), ("deny", deny)):
            getattr(settings, effect).extend(PermissionRule.parse(rule, effect=effect) for rule in rules)
        settings.mode = mode
        return PermissionResolver(PermissionPolicy(settings), execution_mode=execution_mode).prepare(
            ToolCall("shell", {"command": command}, "c"), execute_command_tool,
            backend=LocalExecutionBackend(tmp_path, lambda: tmp_path), scope=AccessScope(tmp_path), identity=InvocationIdentity("s"),
        ).decision
    return decide_for


posix_only = pytest.mark.skipif(sys.platform == "win32", reason="PowerShell commands are not taken apart")


@posix_only
@pytest.mark.parametrize("command", [
    "rm notes.txt", "rm -rf build dist/*", "rm -rf ./build", "cd web && rm -rf node_modules",
    "D=$(mktemp -d); cp a $D; rm -rf $D", "rm -rf /tmp/trial", 'rm -rf "$PWD/build"',
    "for f in *.py; do $PYTHON $f; done", 'eval "$(tool env)"; make', "WR=.venv/bin/tool; $WR --version",
    "cat > notes.py <<'E'\nrun('sudo x')\nprint('git push')\nE",
])
@pytest.mark.parametrize("mode", ["acceptEdits", "bypass"])
def test_ordinary_work_in_the_sandbox_is_not_interrupted(decision_for, command, mode):
    assert decision_for(command, mode=mode) == "allow"
    assert decision_for(command, mode="default") == "ask"
    assert decision_for(command, mode=mode, execution_mode="host") == "ask"


@posix_only
@pytest.mark.parametrize("command", [
    "rm -rf .", "rm -rf ./*", "rm -rf *", "rm -r .git", "make; rm -rf ./.git/", 'rm -rf "$PWD"', "rm -rf ..",
    "rm -rf ~/Documents", "rm --recursive --force $HOME/work", "bash -c 'rm -rf .git'", "/bin/rm -rf .git",
    "x=1 sudo make", "if true; then git push; fi", "git -C . push",
])
def test_deleting_all_the_work_is_still_a_question(decision_for, command):
    assert decision_for(command) == "ask"


@posix_only
def test_rules_of_the_users_own_keep_their_meaning(decision_for):
    assert decision_for("rm notes.txt", ask=["shell(rm*)"]) == "ask"
    assert decision_for("$TOOL notes.txt", ask=["shell(rm -rf *)"]) == "ask"
    assert decision_for("$TOOL notes.txt", deny=["shell(terraform *)"]) == "ask"

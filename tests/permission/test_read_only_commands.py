"""Plainly read-only sandbox commands run without a prompt; anything else still asks."""

from pathlib import PurePosixPath

import pytest

from tests.permission.test_command_memory import Paths, resolve
from wright.domain.policy.permission.read_only import read_only_program
from wright.domain.policy.permission.settings import PermissionRule, PermissionSettings
from wright.infrastructure.tools.command import execute_command_tool


@pytest.mark.parametrize("command", [
    "rg -n 'class Foo' src | head -20",
    "rg -l 'x' src -g '*.py'; sed -n '72,96p' src/a.py; sed -n '1,5p' b.py",
    "cat web/src/a.ts; rg -n 'resolve' src tests | head -25",
    "ls -a; find . -name '*.py' -maxdepth 2",
    "git status --short && git diff --stat",
    "git log --oneline -5; git show HEAD:README.md | head",
    "grep -rn foo src 2>/dev/null | wc -l",
    "head -18 a.ts; tail -n 5 b.py",
    "cd web && ls src",
    "git branch; git branch -a --sort=-committerdate; git branch --show-current; git remote -v",
    "git diff --text -- a.py | sort -u -k2,3",
    "echo hi",
    "(cd src && ls -la); pwd",
    "LC_ALL=C sort a.txt | time head -3",
    "timeout 5 cat a.txt",
    "for f in *.py; do printf '%s ' \"$f\"; wc -l < \"$f\"; done",
    "node -v; git reflog -5; git reflog show main",
    "which python3 && python3 --version; command -v node",
    "for i in 1 2 3; do echo $i; sleep 1; done",
    "for f in *.py; do head -3 \"$f\"; done",
    "if [ -f a ]; then cat a; else ls; fi  # which",
    "ls -la | awk '{print $1}' | sort | uniq -c",
    "git stash list; git tag; git config --get user.name; git worktree list",
])
def test_read_only_commands_run_without_asking(command):
    result = resolve(execute_command_tool, {"command": command})

    assert result.decision == "allow"
    assert result.reason_code == "permission.read_only_command"


@pytest.mark.parametrize("command", [
    "sed -i 's/a/b/' f",                       # edits in place
    "sed -n '1w out' f",                       # sed writes a file
    "sed 's/a/b/' f",                          # only explicit print scripts count
    "find . -name '*.pyc' -delete",
    "find . -exec rm {} +",
    "rg --pre ./run foo",                      # runs a preprocessor
    "git -c core.pager=evil log",              # global options can run programs
    "git log --output=out",
    "git checkout main",
    "sort -o out f",
    "git branch new",
    "git branch -a new",
    "git branch -D main",
    "git branch --edit-description",
    "git remote add evil https://example.com/x.git",
    "echo hi > b",
    "cat < a > b",
    "git reflog expire --all", "git reflog delete HEAD@{1}",
    "python3 -v",
    "timeout 5 python3 a.py",
    "GIT_EXTERNAL_DIFF=./x git diff",
    "for PATH in ./bin; do cat a; done",
    "uniq a b",
    "xxd -r a b",
    "awk '{print > \"out\"}' a",
    "awk 'BEGIN{system(\"rm a\")}'",
    "awk -f script a",
    "cargo --version",                         # may run a toolchain the project names
    "python3 -V a.py",
    "git stash", "git stash drop", "git tag v1", "git tag -d v1", "git config user.name x", "git worktree add x",
    "for x in -delete; do find . $x; done",    # the variable may be any option
    "for x in a b; do rm $x; done",
    "if true; then rm a; fi",
    "cat a > b",                               # redirection
    "cat $(evil)",
    "rg foo | xargs rm",
    "rg foo | python3 -",
    "ls; curl example.com",
])
def test_anything_else_still_asks(command):
    result = resolve(execute_command_tool, {"command": command})

    assert result.decision != "allow"


def test_a_program_inside_the_workspace_is_not_trusted_by_its_name():
    class WorkspaceBin(Paths):
        def resolve_executable(self, program, *, cwd):
            return "/project/node_modules/.bin/" + program

    result = resolve(execute_command_tool, {"command": "cat a.txt"}, backend=WorkspaceBin())

    assert result.decision != "allow"


def test_deny_and_ask_rules_still_win():
    denied = resolve(execute_command_tool, {"command": "cat secrets.txt"},
                     settings=PermissionSettings(deny=[PermissionRule.parse("shell(cat secrets*)")]))
    asked = resolve(execute_command_tool, {"command": "rg foo"}, settings=PermissionSettings(ask=[PermissionRule.parse("shell(rg *)")]))

    assert denied.decision == "deny" and denied.reason_code == "permission.deny_rule"
    assert asked.decision != "allow" and "ask rule" in asked.reason


@pytest.mark.parametrize("command,decision", [
    ("ls", "allow"), ("rg x src | head -5", "allow"), ("touch a", "deny"), ("ls > a", "deny"), ("ls && rm a", "deny"),
    ("python -c 1", "deny"), ("$TOOL x", "deny"),
])
def test_plan_mode_runs_only_commands_that_read(command, decision):
    assert resolve(execute_command_tool, {"command": command}, settings=PermissionSettings(mode="plan")).decision == decision


def test_plan_mode_refuses_a_reader_that_wants_the_network_or_out_of_the_sandbox():
    plan = PermissionSettings(mode="plan")
    assert resolve(execute_command_tool, {"command": "ls", "network": True}, settings=plan).decision == "deny"


def test_plan_mode_asks_about_a_reader_where_the_user_wants_to_be_asked():
    plan = PermissionSettings(mode="plan", read_only_commands=False)
    asked = resolve(execute_command_tool, {"command": "ls"}, settings=plan)

    # Nobody is there to answer in this test.
    assert asked.source == "no_interaction" and asked.prompt.reason_code == "permission.needs_approval"


def test_plan_mode_refuses_every_command_outside_the_sandbox():
    from wright.application.permission.workflow import AuthorizationWorkflow
    from wright.domain.model.tool import ToolCall
    from wright.domain.policy.permission.resolver import PermissionPolicy
    from wright.domain.policy.permission.scope import AccessScope
    from wright.domain.policy.permission.types import InvocationIdentity

    result = AuthorizationWorkflow(PermissionPolicy(PermissionSettings(mode="plan")), execution_mode="host").resolve(
        ToolCall("shell", {"command": "ls"}, "call"), execute_command_tool, backend=Paths(),
        scope=AccessScope(PurePosixPath("/project")), identity=InvocationIdentity("session"),
    )

    assert result.decision == "deny"


def test_host_mode_still_asks():
    from wright.application.permission.workflow import AuthorizationWorkflow
    from wright.domain.model.tool import ToolCall
    from wright.domain.policy.permission.resolver import PermissionPolicy
    from wright.domain.policy.permission.scope import AccessScope
    from wright.domain.policy.permission.types import InvocationIdentity

    result = AuthorizationWorkflow(PermissionPolicy(), execution_mode="host").resolve(
        ToolCall("shell", {"command": "ls"}, "call"), execute_command_tool, backend=Paths(),
        scope=AccessScope(PurePosixPath("/project")), identity=InvocationIdentity("session"),
    )

    assert result.decision != "allow"


@pytest.mark.parametrize("name,args,expected", [
    ("rg", ("-n", "x", "src"), True),
    ("sed", ("-n", "/def /p", "f"), True),
    ("sed", ("-n", "-e", "5p", "f"), True),
    ("sed", ("--in-place", "s/a/b/", "f"), False),
    ("find", ("-fprint", "out"), False),
    ("git", ("diff", "--ext-diff"), False),
    # The same options in the other spellings the programs accept.
    ("sort", ("-oout", "f"), False),
    ("sort", ("-uo", "out", "f"), False),
    ("sort", ("--outp=out", "f"), False),
    ("sort", ("--compress-prog=./run", "f"), False),
    ("tree", ("-ao", "out"), False),
    ("tree", ("-R", "-H", ".", "-L", "1"), False),
    ("file", ("-bC", "-m", "magic"), False),
    ("git", ("log", "-p", "--ext-d"), False),
    ("git", ("grep", "-nO./run", "x"), False),
    ("git", ("grep", "--open=./run", "x"), False),
    ("python3", ("-V",), True),
    ("python3", ("a.py",), False),
    ("bash", ("-c", "ls"), False),
])
def test_read_only_program_table(name, args, expected):
    assert read_only_program(str(PurePosixPath("/usr/bin") / name), args) is expected


def test_turned_off_in_settings_every_command_asks_again():
    result = resolve(execute_command_tool, {"command": "rg foo"}, settings=PermissionSettings(read_only_commands=False))

    assert result.decision != "allow"


def test_the_switch_must_be_a_boolean_and_defaults_on():
    data = {"version": 2, "readOnlyCommands": "yes"}
    with pytest.raises(TypeError):
        PermissionSettings.from_dict(data)
    assert PermissionSettings.from_dict({"version": 2}).read_only_commands is True


def test_a_rule_does_not_answer_for_the_variable_of_a_loop():
    settings = PermissionSettings(allow=[PermissionRule.parse("shell(git status*)")])
    result = resolve(execute_command_tool, {"command": "for x in push; do git $x; done"}, settings=settings)

    assert result.decision != "allow"

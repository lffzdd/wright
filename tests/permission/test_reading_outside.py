"""The file tools read outside the project what any sandboxed command can read there, and nothing more."""
from __future__ import annotations

import shutil
import sys
import tempfile
from dataclasses import replace

import pytest

from wright.application.permission.service import PermissionService
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.core.true_paths import resolved
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall
from wright.domain.policy.permission.resolver import PermissionPolicy
from wright.domain.policy.permission.scope import AccessScope
from wright.domain.policy.permission.settings import PermissionRule, PermissionSettings
from wright.domain.policy.permission.types import (
    InvocationIdentity,
    PermissionSubject,
)
from wright.infrastructure.config.permission_store import FilePermissionRepository
from wright.infrastructure.runtime import (
    AuthorizedExecution,
    LocalExecutionBackend,
    sandbox_profile,
)
from wright.infrastructure.tools.file.read import read_file_tool
from wright.infrastructure.tools.file.search import grep_tool
from wright.infrastructure.tools.file.write import write_file_tool

pytestmark = [
    pytest.mark.usefixtures("asks_first"),
    pytest.mark.skipif(sys.platform == "win32", reason="Windows opens only the granted folders to commands"),
]
OPEN = ("allow", "permission.open_read")


@pytest.fixture
def home(monkeypatch):
    # Not pytest's folder: on Linux that is in /tmp, which commands do not see.
    path = resolved(tempfile.mkdtemp(prefix="wright-home-", dir="/var/tmp"))
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "KUBECONFIG", "GH_CONFIG_DIR", "HISTFILE", "CARGO_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(path))
    monkeypatch.setenv("WRIGHT_HOME", str(path / ".wright"))
    sandbox_profile._closed_to_all.cache_clear()
    for name in (".ssh/id_ed25519", ".npmrc", ".wright/other.json", "other/.env", "other/.env.example", "other/readme", "work/readme"):
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(f"content of {name}\n")
    yield path
    sandbox_profile._closed_to_all.cache_clear()
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def ask(home):
    work = home / "work"
    identity = InvocationIdentity("reading")
    session = Session.create("reading", work)
    backend = LocalExecutionBackend(work, session.get_cwd)

    def ask(tool, *, execution="sandbox", interaction="agent", settings=None, **arguments):
        session.authorization.set_modes(permission_mode="default", interaction_mode=interaction)
        subject = PermissionSubject(tool.name, False, tool.describe_access, lambda _: None)
        call = ToolCall(tool.name, arguments, "call")
        if settings is not None or execution == "host":
            workflow = AuthorizationWorkflow(PermissionPolicy(settings), execution_mode=execution)
            return workflow.resolve(call, subject, backend=backend, scope=AccessScope(work), identity=identity)
        service = PermissionService(FilePermissionRepository(work), execution_factory=AuthorizedExecution)
        return service.authorize(session, call, subject, backend=backend).resolution

    ask.backend = backend
    return ask


def answer(resolution):
    return resolution.decision, resolution.reason_code


@pytest.mark.parametrize("interaction", ["agent", "ask", "plan"])
def test_an_ordinary_file_elsewhere_is_read_without_a_question(ask, home, interaction):
    for name in ("other/readme", "other/.env.example"):
        assert answer(ask(read_file_tool, file=str(home / name), interaction=interaction)) == OPEN


@pytest.mark.parametrize("name", ["other/.env", ".ssh/id_ed25519", ".ssh", ".npmrc", ".wright/other.json"])
def test_what_commands_cannot_read_is_still_a_question(ask, home, name):
    assert ask(read_file_tool, file=str(home / name)).decision == "deny"  # nobody is there to ask


def test_a_link_counts_as_the_place_it_leads_to(ask, home):
    (home / "other/key").symlink_to(home / ".ssh/id_ed25519")
    assert ask(read_file_tool, file=str(home / "other/key")).decision == "deny"


def test_writing_there_is_still_a_question(ask, home):
    assert ask(write_file_tool, file=str(home / "other/new"), content="x").decision == "deny"


def test_a_host_session_still_asks(ask, home):
    assert ask(read_file_tool, file=str(home / "other/readme"), execution="host").decision == "deny"


def test_the_setting_and_the_rules_of_the_user_come_first(ask, home):
    target = str(home / "other/readme")
    assert answer(ask(read_file_tool, file=target, settings=PermissionSettings())) == OPEN
    assert ask(read_file_tool, file=target, settings=PermissionSettings(read_only_commands=False)).decision == "deny"
    for effect in ("deny", "ask"):
        settings = PermissionSettings(**{effect: [PermissionRule.parse(f"read({target})")]})
        assert ask(read_file_tool, file=target, settings=settings).decision == "deny"


def test_a_search_leaves_out_what_is_closed(ask, home):
    allowed = ask(grep_tool, pattern="content", path=str(home))
    assert answer(allowed) == OPEN
    execution = AuthorizedExecution(ask.backend, allowed.grant)
    start = execution.resolve_path(str(home))
    found = {entry.path.value.removeprefix(f"{home}/") for entry in execution.glob(start, "**/*").entries if entry.metadata.kind == "file"}
    assert found == {"other/.env.example", "other/readme", "work/readme"}
    for name in ("other/.env", ".ssh/id_ed25519"):
        with pytest.raises(PermissionError):
            execution.read_bytes(replace(start, value=str(home / name)))

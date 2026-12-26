"""Shell egress decisions issued and remembered through the permission service."""

from dataclasses import replace

import pytest

from wright.application.permission.service import PermissionService
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.application.workspace.grants import list_grants
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall
from wright.domain.policy.permission.egress import decide_egress
from wright.domain.policy.permission.settings import (
    PermissionConfiguration,
    PermissionSettings,
)
from wright.domain.policy.permission.types import PermissionResponse
from wright.infrastructure.config.permission_store import FilePermissionRepository
from wright.infrastructure.runtime import AuthorizedExecution, LocalExecutionBackend
from wright.infrastructure.tools.command import execute_command_tool

pytestmark = pytest.mark.usefixtures("asks_first")


@pytest.fixture
def boundary(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    session = Session.create("egress", root)
    service = PermissionService(FilePermissionRepository(root), execution_factory=AuthorizedExecution)
    return session, service, LocalExecutionBackend(root, session.get_cwd)


def authorize(boundary, answers, **arguments):
    session, service, backend = boundary
    prompts = []

    def approve(request):
        prompts.append(request.prompt)
        return PermissionResponse(answers.pop(0))
    call = ToolCall("shell", {"command": "touch built", **arguments}, "call")
    invocation = service.authorize(session, call, execute_command_tool, backend=backend, requires_execution=True,
                                   workflow=AuthorizationWorkflow(approval_handler=approve))
    assert invocation.execution is not None
    return invocation.execution._egress, prompts


def test_host_answer_is_saved_as_a_shared_host_rule(boundary):
    session, service, _ = boundary
    egress, prompts = authorize(boundary, ["allow_once", "allow_session_network_host"])
    assert egress.decide("pypi.org", 443, private=False)
    assert prompts[-1].operation == "network_connect"
    rows = [row for row in list_grants(session, service)["grants"] if row["resource_kind"] == "network"]
    assert rows and rows[0]["target"] == "pypi.org:443"
    later, later_prompts = authorize(boundary, ["allow_once"])
    assert later.decide("pypi.org", 443, private=False) and len(later_prompts) == 1


def test_the_browser_learns_whether_a_rule_decides_a_host(boundary, monkeypatch):
    session, service, _ = boundary
    rules = {"allow": ["network(api.example.com)"], "ask": ["network(unpkg.com)"], "deny": ["network(cdn.jsdelivr.net)"]}
    settings = PermissionSettings.from_dict({"version": 2, "permissions": rules})
    snapshot = service.snapshot(session)
    monkeypatch.setattr(service, "snapshot", lambda _session: replace(snapshot, settings=settings))
    hosts = ("api.example.com", "unpkg.com", "cdn.jsdelivr.net", "fonts.gstatic.com")
    assert [service.host_rule(session, host, 443, False) for host in hosts] == ["allow", "ask", "deny", ""]


def test_background_commands_are_never_asked(boundary):
    egress, prompts = authorize(boundary, ["allow_once"], run_in_background=True)
    assert not egress.decide("pypi.org", 443, private=False) and len(prompts) == 1


def test_command_network_approval_covers_public_hosts_only(boundary):
    egress, _prompts = authorize(boundary, ["allow_once_network"], network=True)
    assert egress.decide("pypi.org", 443, private=False)
    egress.end_interaction()
    assert not egress.decide("10.0.0.2", 443, private=True)


def test_egress_policy_preserves_protected_destinations_and_prior_denials(boundary):
    _session, service, _backend = boundary
    network = "allow"
    service.sandbox_network_policy = lambda: network
    egress, prompts = authorize(boundary, ["allow_once"])
    assert egress.decide("example.org", 443, private=False)
    egress.end_interaction()
    assert not egress.decide("127.0.0.1", 8080, private=True)
    assert len(prompts) == 1
    network = "deny"
    assert not egress.still_allowed("example.org", 443, private=False)


def test_packages_install_without_a_question(boundary):
    _session, service, _backend = boundary
    enabled = True
    service.sandbox_package_registries = lambda: enabled
    egress, prompts = authorize(boundary, ["allow_once"], run_in_background=True)
    assert egress.decide("pypi.org", 443, private=False) and egress.decide("Registry.npmjs.org.", 443, private=False)
    # Composer gets itself from its site and every package from GitHub.
    for host in ("getcomposer.org", "repo.packagist.org", "api.github.com", "codeload.github.com", "github.com",
                 "proxy.golang.org", "storage.googleapis.com"):
        assert egress.decide(host, 443, private=False)
    assert len(prompts) == 1  # the command itself
    for host, port, private in (("pypi.org", 80, False), ("pypi.org", 443, True), ("upload.pypi.org", 443, False),
                                ("pypi.org.example.com", 443, False), ("github.com", 22, False), ("gist.github.com", 443, False)):
        assert not egress.decide(host, port, private=private)
    service.sandbox_network_policy = lambda: "deny"
    assert not authorize(boundary, ["allow_once"], run_in_background=True)[0].decide("pypi.org", 443, private=False)
    enabled = False
    assert not egress.still_allowed("pypi.org", 443, private=False)


@pytest.mark.parametrize("effect", ["deny", "ask"])
def test_a_rule_of_the_user_closes_a_registry(effect):
    settings = PermissionConfiguration.from_settings(PermissionSettings.from_dict(
        {"version": 2, "permissions": {effect: ["network(pypi.org)"]}}))
    verdict = decide_egress("pypi.org", 443, private=False, settings=settings, package_registries=True).verdict
    assert verdict == effect


def without_a_person(boundary, **arguments):
    session, service, backend = boundary
    call = ToolCall("shell", {"command": "touch built", **arguments}, "call")
    return service.authorize(session, call, execute_command_tool, backend=backend, requires_execution=True,
                             workflow=AuthorizationWorkflow())


def test_a_request_for_the_network_does_not_stop_a_run_that_nobody_watches(boundary):
    session, service, _backend = boundary
    service.sandbox_package_registries = lambda: True
    session.authorization.set_modes(permission_mode="acceptEdits", interaction_mode="agent")
    invocation = without_a_person(boundary, network=True)
    assert invocation.resolution.decision == "allow", invocation.resolution.reason
    egress = invocation.execution._egress
    assert not invocation.resolution.grant.network_enabled
    assert egress.decide("pypi.org", 443, private=False) and not egress.decide("example.org", 443, private=False)
    service.sandbox_egress_mode = lambda: "legacy"
    assert without_a_person(boundary, network=True).resolution.decision == "deny"

"""Reading official documentation and calling a server on this computer need no question."""

from dataclasses import replace

import pytest

from tests.http_tool import http_request_tool
from wright.application.permission.service import PermissionService
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall
from wright.domain.policy.permission.documentation import is_documentation
from wright.domain.policy.permission.resolver import PermissionPolicy
from wright.domain.policy.permission.settings import (
    MatchContext,
    PermissionRule,
    PermissionSettings,
)
from wright.domain.policy.permission.types import PermissionSubject
from wright.infrastructure.config.permission_store import FilePermissionRepository
from wright.infrastructure.runtime import AuthorizedExecution, LocalExecutionBackend
from wright.infrastructure.tools.web_fetch import web_fetch_tool
from wright.infrastructure.tools.web_search import optional_web_search_tools

pytestmark = pytest.mark.usefixtures("asks_first")
DOCS = "https://docs.python.org/3/library/json.html"
HERE = "http://127.0.0.1:8931/health"


@pytest.fixture
def ask(tmp_path):
    session = Session.create("requests", tmp_path)
    service = PermissionService(FilePermissionRepository(tmp_path), execution_factory=AuthorizedExecution)
    backend = LocalExecutionBackend(tmp_path, session.get_cwd)

    def ask(tool, url, *, mode="default", interaction="agent", served=(), reach=False, registries=False, **arguments):
        session.authorization.set_modes(permission_mode=mode, interaction_mode=interaction)
        subject = replace(PermissionSubject(tool.name, False, tool.describe_access, lambda _: None),
                          served_ports=lambda: frozenset(served), commands_reach_local_servers=lambda: reach,
                          commands_reach_registries=lambda: registries)
        found = service.authorize(session, ToolCall(tool.name, {"url": url, **arguments}, "call"), subject,
                                  backend=backend, workflow=AuthorizationWorkflow()).resolution
        return found.decision, found.reason_code

    return ask


@pytest.mark.parametrize(("url", "listed"), [
    (DOCS, True), ("https://DOCS.python.org:443/3/", True), ("http://docs.python.org/3/", False),
    ("https://docs.python.org:8443/", False), ("https://me:pw@docs.python.org/", False),
    ("https://docs.python.org.example.com/", False), ("https://evil.docs.python.org/", False), ("https://docs.python.org:x/", False),
])
def test_only_the_listed_sites_count_as_documentation(url, listed):
    assert is_documentation(url) is listed


def test_documentation_is_read_without_a_question(ask):
    for interaction in ("agent", "ask"):
        assert ask(web_fetch_tool, DOCS, interaction=interaction) == ("allow", "permission.documentation")
    assert ask(web_fetch_tool, "https://example.com/")[0] == "deny"
    # It can carry headers and a body.
    assert ask(http_request_tool, DOCS)[0] == "deny"


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_a_server_of_this_session_is_called_without_a_question(ask, method):
    assert ask(http_request_tool, HERE, served={8931}, method=method) == ("allow", "permission.own_service")
    assert ask(http_request_tool, HERE, served={9000}, method=method)[0] == "deny"


def test_other_servers_here_are_reached_where_commands_reach_them(ask):
    for url in (HERE, "http://localhost:3000/", "http://[::1]:3000/"):
        assert ask(http_request_tool, url, mode="acceptEdits", reach=True) == ("allow", "permission.local_service")
    assert ask(http_request_tool, HERE, mode="acceptEdits", reach=False)[0] == "deny"
    assert ask(http_request_tool, HERE, mode="default", reach=True)[0] == "deny"
    for url in ("http://192.168.1.1/", "http://169.254.169.254/latest", "https://example.com/"):
        assert ask(http_request_tool, url, mode="acceptEdits", reach=True, served={80, 443})[0] == "deny"


def test_registries_are_read_where_commands_reach_them(ask):
    newest = "https://pypi.org/pypi/ruff/json"
    for tool in (http_request_tool, web_fetch_tool):
        for mode in ("acceptEdits", "bypass"):
            assert ask(tool, newest, mode=mode, registries=True) == ("allow", "permission.package_registry")
        assert ask(tool, newest, mode="acceptEdits")[0] == "deny"
        assert ask(tool, newest, registries=True)[0] == "deny"
    assert ask(http_request_tool, newest, mode="acceptEdits", registries=True, method="POST")[0] == "deny"
    for url in ("http://pypi.org/pypi/ruff/json", "https://pypi.org:8443/", "https://pypi.org.example.com/", "https://upload.pypi.org/"):
        assert ask(http_request_tool, url, mode="acceptEdits", registries=True)[0] == "deny"


def test_the_web_is_searched_without_a_question_where_edits_need_none(ask):
    search = optional_web_search_tools({"TAVILY_API_KEY": "test"})[0]
    for mode in ("acceptEdits", "bypass"):
        assert ask(search, "", mode=mode, query="ruff") == ("allow", "permission.web_search")
    assert ask(search, "", query="ruff")[0] == "deny"
    # Opening a page is another matter: the address itself can carry something out.
    assert ask(web_fetch_tool, "https://example.com/?q=1", mode="acceptEdits")[0] == "deny"


def test_registries_are_closed_with_the_settings_of_the_sandbox():
    service = PermissionService.__new__(PermissionService)
    for registries, policy, reached in ((True, "ask", True), (True, "deny", False), (False, "ask", False)):
        service.sandbox_package_registries, service.sandbox_network_policy = (lambda on=registries: on), (lambda is_=policy: is_)
        assert service.commands_reach_registries() is reached


def test_ask_mode_still_refuses_to_change_anything(ask):
    assert ask(http_request_tool, HERE, interaction="ask", served={8931}, method="POST")[0] == "deny"


@pytest.mark.parametrize("effect", ["deny", "ask"])
def test_rules_of_the_user_come_first(effect):
    settings = PermissionSettings(**{effect: (PermissionRule("web_fetch"), PermissionRule("http_request"))})
    context = MatchContext(url=DOCS, documentation=True, local_service="session", package_registry=True)
    for tool, arguments in ((web_fetch_tool, {"url": DOCS}), (http_request_tool, {"url": HERE})):
        found = PermissionPolicy(settings).apply(
            tool.describe_access(arguments), tool_name=tool.name, subject=arguments["url"], in_scope=True, context=context)
        assert found[0] == effect

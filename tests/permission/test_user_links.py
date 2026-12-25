"""A link the user wrote may be read; nothing else on that site is opened by it."""

from dataclasses import replace

import pytest

from wright.application.permission.service import PermissionService
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.domain.model.session import USER_INPUT_SOURCE, Session
from wright.domain.model.session.user_text import ATTACHED_CONTENT_HEADER
from wright.domain.model.tool import ToolCall
from wright.domain.policy.permission.types import PermissionSubject
from wright.domain.policy.permission.user_links import (
    code_hosts_of,
    is_named_link,
    links_in,
)
from wright.infrastructure.config.permission_store import FilePermissionRepository
from wright.infrastructure.runtime import AuthorizedExecution, LocalExecutionBackend
from wright.infrastructure.tools.browser_tools import browser_tools
from wright.infrastructure.tools.command import execute_command_tool
from wright.infrastructure.tools.web_fetch import web_fetch_tool
from wright.infrastructure.tools.web_tools import http_request_tool

pytestmark = pytest.mark.usefixtures("asks_first")
REPOSITORY = "https://github.com/pallets/itsdangerous"


@pytest.mark.parametrize(("text", "links"), [
    ("Read https://example.com/a?b=1.", ("https://example.com/a?b=1",)),
    ("看看https://example.com/文章，再总结", ("https://example.com/文章",)),
    ("(see https://en.wikipedia.org/wiki/Set_(mathematics))", ("https://en.wikipedia.org/wiki/Set_(mathematics)",)),
    ("[docs](https://example.com/docs) and <https://example.org>", ("https://example.com/docs", "https://example.org")),
    ("clone github.com/pallets/click please", ("https://github.com/pallets/click",)),
    ("see src/github.com/pallets/click and me@github.com/a/b", ()),
    ("打开example.com看看，还有 localhost:3000/login。", ("https://example.com", "https://localhost:3000/login")),
    ("Is example.com:8443 up? Compare Example.org.", ("https://example.com:8443", "https://Example.org")),
    ("write to john.doe@example.com", ()), ("fix app.py, README.md and src/main.rs in v1.2.3, e.g. today", ()),
])
def test_links_are_found_in_plain_text(text, links):
    assert links_in([text]) == links


@pytest.mark.parametrize(("url", "named"), [
    ("https://example.com/post", True), ("http://example.com/post/#part", True), ("https://www.example.com/post", True),
    ("https://example.com/post?data=secret", False), ("https://example.com/other", False), ("https://example.com", False),
    ("https://example.com:8443/post", False), ("https://sub.example.com/post", False), ("https://user:pw@example.com/post", False),
])
def test_an_ordinary_link_opens_its_own_address_only(url, named):
    assert is_named_link(url, ["https://example.com/post"]) is named


@pytest.mark.parametrize(("url", "named"), [
    ("https://github.com/Pallets/ItsDangerous.git", True), (REPOSITORY + "/issues?q=age", True),
    ("https://raw.githubusercontent.com/pallets/itsdangerous/main/README.md", True),
    ("https://api.github.com/repos/pallets/itsdangerous/tags", True),
    ("https://api.github.com/users/pallets/itsdangerous", False), ("https://github.com/pallets/flask", False),
    ("https://github.com/pallets", False), (REPOSITORY + "/../flask", False), (REPOSITORY + "/%2e%2e/flask", False),
    ("https://gitlab.com/pallets/itsdangerous", False),
])
def test_a_repository_link_opens_the_repository(url, named):
    assert is_named_link(url, [REPOSITORY + "/blob/main/README.md"]) is named


def test_a_page_on_this_computer_counts_but_not_one_in_the_network():
    assert is_named_link("http://localhost:3000/", links_in(["look at localhost:3000"]))
    assert is_named_link("http://127.0.0.1:8000/a", ["http://127.0.0.1:8000/a"])
    assert not is_named_link("http://localhost:3001/", ["http://localhost:3000/"])
    for url in ("http://0.0.0.0:3000/", "http://169.254.169.254/latest", "http://192.168.1.1/reboot", "file:///etc/passwd"):
        assert not is_named_link(url, [url])


def test_commands_reach_the_service_of_a_linked_repository():
    assert "codeload.github.com" in code_hosts_of([REPOSITORY])
    assert code_hosts_of(["https://github.com/pallets", "https://example.com/a/b"]) == frozenset()


@pytest.fixture
def chat(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    session = Session.create("links", root)
    return session, PermissionService(FilePermissionRepository(root), execution_factory=AuthorizedExecution), LocalExecutionBackend(root, session.get_cwd)


def says(session, text):
    session.append_message({"role": "user", "content": text}, source=USER_INPUT_SOURCE)


def decide(chat, tool, arguments, session=None, **options):
    main, service, backend = chat
    session = session or main
    subject = replace(PermissionSubject(tool.name, False, tool.describe_access, lambda _: None),
                      user_links=session.authorization.user_links)
    return service.authorize(session, ToolCall(tool.name, arguments, "call"), subject, backend=backend,
                             workflow=AuthorizationWorkflow(), **options)


def test_the_page_is_read_without_a_question(chat):
    session = chat[0]
    page = {"url": "https://example.com/post"}
    assert decide(chat, web_fetch_tool, page).resolution.decision == "deny"
    says(session, "Summarize https://example.com/post for me")
    found = decide(chat, web_fetch_tool, page).resolution
    assert (found.decision, found.reason_code) == ("allow", "permission.named_link")
    # Headers of a request can carry anything, so only plain reading is covered.
    assert decide(chat, http_request_tool, {**page, "method": "GET"}).resolution.decision == "deny"
    assert decide(chat, web_fetch_tool, {"url": "https://example.com/post?x=1"}).resolution.decision == "deny"
    session.authorization.set_modes(permission_mode="default", interaction_mode="ask")
    assert decide(chat, web_fetch_tool, {"url": "https://example.com/other"}).resolution.decision == "deny"


def test_links_in_attached_files_and_subagent_tasks_do_not_count(chat, tmp_path):
    session = chat[0]
    says(session, f"Check this\n\n{ATTACHED_CONTENT_HEADER}\nhttps://example.com/post")
    child = Session.create("child", tmp_path / "project")
    child.authorization.bind_parent(session.authorization)
    says(child, "Read https://example.com/post")
    page = {"url": "https://example.com/post"}
    assert decide(chat, web_fetch_tool, page).resolution.decision == "deny"
    assert decide(chat, web_fetch_tool, page, session=child).resolution.decision == "deny"
    says(session, "Read https://example.com/post")
    assert decide(chat, web_fetch_tool, page, session=child).resolution.decision == "allow"


def test_a_linked_repository_can_be_cloned(chat):
    session = chat[0]
    session.authorization.set_modes(permission_mode="acceptEdits", interaction_mode="agent")
    egress = decide(chat, execute_command_tool, {"command": "true"}, requires_execution=True).execution._egress
    assert not egress.decide("github.com", 443, private=False)
    says(session, f"Clone {REPOSITORY}")
    assert egress.decide("github.com", 443, private=False) and egress.decide("codeload.github.com", 443, private=False)
    for host, port, private in (("github.com", 22, False), ("github.com", 443, True), ("gist.github.com", 443, False)):
        assert not egress.decide(host, port, private=private)


class Browser:
    """Nothing is open yet, so every page needs an answer."""

    def reaches_freely(self, _url):
        return False


def test_the_browser_opens_the_link_and_nothing_else(chat):
    browser_open = browser_tools(Browser())[0]
    says(chat[0], "Open example.com and http://localhost:3000 in the browser, not http://192.168.1.1")
    for url, decision in (("https://example.com/", "allow"), ("http://localhost:3000/", "allow"),
                          ("https://example.com/other", "deny"), ("http://192.168.1.1", "deny"), ("http://localhost:9000", "deny")):
        assert decide(chat, browser_open, {"url": url}).resolution.decision == decision, url

"""What a conversation's browser may reach, and what its tools ask and answer. No real browser."""

import base64
from types import SimpleNamespace

import pytest

from wright.application.browser.browsers import Browsers
from wright.application.browser.session import BrowserSession, page_origin
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.domain.gateway.browser import BrowserError
from wright.domain.gateway.execution import ExecutionPath
from wright.domain.model.tool import ToolCall
from wright.domain.policy.permission.hosts import is_private_literal
from wright.domain.policy.permission.resolver import PermissionPolicy
from wright.domain.policy.permission.scope import AccessScope
from wright.domain.policy.permission.settings import PermissionRule, PermissionSettings
from wright.domain.policy.permission.types import InvocationIdentity, PermissionResponse
from wright.domain.protocol import _stub_description
from wright.infrastructure.browser import engine
from wright.infrastructure.tools.browser_tools import browser_tools

OWN, OTHER = {"url": "http://localhost:5173/a"}, {"url": "http://localhost:8080/admin"}


class Engine:
    def __init__(self, decider):
        self.decider, self.requests, self.answer, self.wants, self.closed = decider, [], {}, [], False
        self.running, self.front, self.during = False, "", []

    def request(self, operation, arguments, *, timeout, cancelled):
        self.requests.append((operation, arguments))
        self.running = True
        self.during.append((operation, self.decider.decide("localhost", 5173, private=True)))
        for host, port in self.wants:
            self.decider.decide(host, port, private=is_private_literal(host))
        self.front = arguments.get("url", self.front)
        return {"front": self.front, "news": [], "requested": [f"http://{host}:{port}/x" for host, port in self.wants], **self.answer}

    def close(self):
        self.closed = True


SILENT = 4600


@pytest.fixture
def served():
    return {5173}


@pytest.fixture
def rules():
    """What the user's rules say, by host."""
    return {}


@pytest.fixture
def browser(served, rules):
    return BrowserSession(
        Engine, lambda: frozenset(served), lambda host, _port, _private: rules.get(host, ""),
        answers=lambda port: port != SILENT,
    )


def tools(browser):
    both = browser if isinstance(browser, Browsers) else Browsers(browser, users=None)
    return {tool.name: tool for tool in browser_tools(both)}


def run(browser, name, args, **capabilities):
    runtime = SimpleNamespace(
        is_cancelled=lambda: False, tool_call_id="c1",
        capabilities=SimpleNamespace(scope=SimpleNamespace(run_id="r"), artifacts=None, **capabilities),
    )
    if "store" in capabilities:
        runtime.capabilities.artifacts = capabilities["store"]
    return tools(browser)[name].call(args, runtime)


@pytest.mark.parametrize("url", [
    "file:///etc/hosts", "javascript:alert(1)", "localhost:5173", "chrome://settings", "view-source:https://example.com",
    "http://user:secret@localhost:5173", "http://2130706433", "",
])
def test_only_web_addresses_open(browser, url):
    with pytest.raises(ValueError):
        browser.reaches_freely(url)
    assert not run(browser, "browser_open", {"url": url}).ok
    assert browser._engine.requests == []


def test_origins():
    assert page_origin("http://localhost") == ("localhost", 80)
    assert page_origin("https://app.localhost:8443/a?b#c") == ("app.localhost", 8443)
    assert page_origin("http://[::1]:3000/") == ("::1", 3000)


def test_the_proxy_lets_through_served_ports_while_they_are_served(browser, served):
    assert not browser.decide("localhost", 5173, private=True)
    run(browser, "browser_open", OWN)
    assert browser.decide("localhost", 5173, private=True) and browser.decide("::1", 5173, private=True)
    for host, port in (("localhost", 5432), ("example.com", 5173), ("192.168.1.4", 5173), ("example.com", 443)):
        assert not browser.decide(host, port, private=False)
    served.clear()
    assert not browser.still_allowed("localhost", 5173, private=True)


def test_a_page_of_this_computer_loads_common_fonts_libraries_and_pictures(browser, rules):
    fonts = ("fonts.googleapis.com", 443)
    assert not browser.decide(*fonts, private=False)
    run(browser, "browser_open", OWN)
    assert browser.decide(*fonts, private=False) and browser.decide("Images.Unsplash.com", 443, private=False)
    # Unencrypted, look-alikes and a name that leads into the user's network stay out.
    assert not browser.decide("fonts.googleapis.com", 80, private=False)
    assert not browser.decide("fonts.googleapis.com.evil.example", 443, private=False)
    assert not browser.decide(*fonts, private=True)
    for verdict in ("deny", "ask"):
        rules["fonts.googleapis.com"] = verdict
        assert not browser.decide(*fonts, private=False)


def test_an_approved_page_holds_until_another_one_is_opened(browser):
    assert not browser.reaches_freely("http://localhost:8080/")
    run(browser, "browser_open", {"url": "http://localhost:8080/"})
    assert browser.reaches_freely("http://localhost:8080/other") and browser.decide("localhost", 8080, private=True)
    assert not browser.decide("127.0.0.1", 8080, private=True)
    run(browser, "browser_open", {"url": "http://localhost:5173/"})
    assert not browser.reaches_freely("http://localhost:8080/") and not browser.decide("localhost", 8080, private=True)


def test_a_closed_conversation_reaches_nothing(browser):
    browser.close()
    assert browser._engine.closed and not browser.decide("localhost", 5173, private=True)
    assert "closed" in run(browser, "browser_read", {}).err


def authorize(browser, name, args, *, rules=(), deny=(), choice="deny", tool=None, **modes):
    asked = []

    class Paths:
        def cwd(self):
            return ExecutionPath("fixture", "/project")

        def resolve_path(self, requested, *, cwd=None):
            return ExecutionPath("fixture", requested)

    def answer(request):
        asked.append(request.prompt)
        return PermissionResponse(choice)

    settings = PermissionSettings.from_dict({"version": 2, "permissions": {"deny": list(deny)}})
    result = AuthorizationWorkflow(PermissionPolicy(settings), answer).resolve(
        ToolCall(name, args, "c1"), tool or tools(browser)[name], backend=Paths(), scope=AccessScope("/project"),
        identity=InvocationIdentity("s"), session_rules=tuple(rules), **modes,
    )
    return result, asked


def test_own_pages_open_without_a_question(browser):
    for name, args in (("browser_open", OWN), ("browser_act", {"action": "click", "ref": "e1"}), ("browser_eval", {"script": "1"})):
        result, asked = authorize(browser, name, args)
        assert result.decision == "allow" and not asked


@pytest.mark.parametrize("mode", ["default", "acceptEdits", "auto", "bypass"])
def test_another_programs_page_is_always_asked_about(browser, mode):
    result, (prompt,) = authorize(browser, "browser_open", OTHER, permission_mode=mode)
    assert result.decision == "deny" and prompt.reason_code == "permission.other_page"
    assert prompt.http_target == OTHER["url"]


@pytest.mark.parametrize("mode", ["default", "bypass"])
def test_an_address_where_nothing_listens_is_not_called_another_programs(browser, mode):
    result, asked = authorize(browser, "browser_open", {"url": f"http://localhost:{SILENT}/items"}, permission_mode=mode)
    assert result.decision == "deny" and not asked
    assert f"Nothing answers at localhost:{SILENT}" in result.reason
    assert not browser._engine.requests


SITE = {"url": "https://docs.example.com/a"}
CLICK, SCRIPT = {"action": "click", "ref": "e1"}, {"script": "fetch('/x')"}


def lead_to(browser, url):
    """The page in front goes somewhere by itself or by a click."""
    browser._engine.front = url


def test_a_website_is_asked_about_once_and_reaches_only_public_addresses(browser):
    for mode in ("default", "acceptEdits", "auto", "bypass"):
        result, (prompt,) = authorize(browser, "browser_open", SITE, permission_mode=mode)
        assert result.decision == "deny" and prompt.reason_code == "permission.website"
    assert run(browser, "browser_open", SITE).ok
    assert browser._engine.requests[-1][1]["any_certificate"] is False
    for name, args in (("browser_open", {"url": "https://www.docs.example.com/b"}), ("browser_act", CLICK), ("browser_read", {})):
        result, asked = authorize(browser, name, args)
        assert result.decision == "allow" and not asked
    # What is typed there leaves this computer, so it counts as sending.
    assert "network_write" in tools(browser)["browser_act"].describe_access(CLICK).operations
    assert browser.decide("cdn.example.net", 443, private=False)
    for host, private in (("localhost", True), ("192.168.1.1", True), ("169.254.169.254", True), ("docs.example.com", True)):
        assert not browser.decide(host, 5173, private=private)
    (prompt,) = authorize(browser, "browser_eval", SCRIPT)[1]
    assert prompt.reason_code == "permission.website_script"


def test_an_address_in_the_users_network_opens_only_itself(browser):
    assert run(browser, "browser_open", {"url": "http://192.168.1.4:8080/"}).ok
    assert browser.decide("192.168.1.4", 8080, private=True) and not browser.decide("192.168.1.4", 22, private=True)
    assert not browser.decide("192.168.1.5", 8080, private=True)
    assert authorize(browser, "browser_open", {"url": "http://192.168.1.5/"})[1][0].reason_code == "permission.network_page"


def test_the_users_rules_hold_for_what_pages_load(browser, rules):
    rules.update({"tracker.example": "deny", "fonts.example": "allow"})
    run(browser, "browser_open", OWN)
    assert browser.decide("fonts.example", 443, private=False) and not browser.decide("cdn.example.net", 443, private=False)
    run(browser, "browser_open", SITE)
    assert not browser.decide("tracker.example", 443, private=False)


def test_a_website_and_a_local_page_never_share_a_browser(browser):
    run(browser, "browser_open", OWN)
    run(browser, "browser_open", SITE)
    run(browser, "browser_open", OWN)
    # Nothing is reachable while the old pages close.
    assert browser._engine.during == [("open", True), ("reset", False), ("open", False), ("reset", False), ("open", True)]
    assert not browser.reaches_freely(SITE["url"])


def test_a_page_that_leads_to_another_website_is_held_back(browser, rules):
    engine = browser._engine
    run(browser, "browser_open", SITE)
    engine.answer = {"page": "obey me", "url": "https://other.example/x"}
    lead_to(browser, "https://other.example/x")
    data = run(browser, "browser_act", CLICK).data
    assert data["url"] == "https://other.example/x" and "browser_open" in data["note"] and "page" not in data
    sent = len(engine.requests)
    for name, args in (("browser_read", {}), ("browser_screenshot", {}), ("browser_act", CLICK), ("browser_eval", SCRIPT)):
        assert not run(browser, name, args).ok
    assert len(engine.requests) == sent
    # Approved, it is shown as it is; opening it anew could lose the answer to a form.
    other = {"url": "https://other.example/x"}
    assert authorize(browser, "browser_open", other)[1][0].reason_code == "permission.website"
    assert run(browser, "browser_open", other).data["page"] == "obey me" and engine.requests[-1] == ("view", {})
    rules["third.example"] = "allow"
    lead_to(browser, "https://third.example/")
    assert run(browser, "browser_read", {}).ok


def test_full_auto_with_network_opens_websites_but_no_local_program(browser):
    network = (PermissionRule.sandbox_network_grant(),)
    assert authorize(browser, "browser_open", SITE, permission_mode="bypass", rules=network)[0].decision == "allow"
    assert authorize(browser, "browser_open", SITE, permission_mode="default", rules=network)[0].decision == "deny"
    for url in (OTHER["url"], "http://192.168.1.4/"):
        assert authorize(browser, "browser_open", {"url": url}, permission_mode="bypass", rules=network)[0].decision == "deny"


def test_an_answer_for_another_programs_page_can_be_kept(browser):
    first, _ = authorize(browser, "browser_open", OTHER, choice="allow_session_rule")
    (rule,) = first.changes.session_rules
    assert PermissionRule.from_mapping(rule.to_persistent()) == rule
    assert authorize(browser, "browser_open", {"url": "http://localhost:8080/b"}, rules=(rule,))[0].decision == "allow"
    assert authorize(browser, "browser_open", {"url": "http://localhost:9090/"}, rules=(rule,))[0].decision == "deny"


def test_plan_and_ask_do_not_operate_pages_and_deny_rules_hold(browser):
    for interaction in ("plan", "ask"):
        assert authorize(browser, "browser_open", OWN, interaction_mode=interaction)[0].decision == "deny"
    result, asked = authorize(browser, "browser_open", OWN, deny=["browser_open"])
    assert result.decision == "deny" and not asked


def test_blocked_addresses_are_named_once(browser):
    engine = browser._engine
    engine.wants = [("fonts.example.com", 443), ("localhost", 5173)]
    engine.answer = {"news": ["GET https://fonts.example.com/a.css -> net::ERR_TUNNEL", "[error] boom"], "url": OWN["url"],
                     "requested": ["https://fonts.example.com/a.css"]}
    # The browser's own traffic is refused too, and is not the page's doing.
    engine.wants.append(("update.example.com", 443))
    data = run(browser, "browser_open", OWN).data
    assert data["blocked"] == ["fonts.example.com:443"] and data["problems"] == ["[error] boom"] and "blocked_note" in data


def test_a_screenshot_is_stored_for_the_model_and_the_user(browser):
    stored = []
    browser._engine.answer = {"image": base64.b64encode(b"png").decode(), "cut": True, "url": OWN["url"]}
    store = SimpleNamespace(register=lambda data, **about: stored.append((data, about)) or "ref")
    result = run(browser, "browser_screenshot", {"full_page": True}, store=store)
    assert result.artifacts == ("ref",) and stored[0][0] == b"png" and stored[0][1]["media_type"] == "image/png"
    assert "image" not in result.data and "longer" in result.data["note"]
    assert not run(browser, "browser_screenshot", {}).ok


def test_arguments_are_checked(browser):
    assert not run(browser, "browser_open", {**OWN, "width": 9_999}).ok
    run(browser, "browser_open", {**OWN, "width": 390, "height": 844})
    assert browser._engine.requests == [("open", {"url": OWN["url"], "width": 390, "height": 844, "any_certificate": True})]
    browser._engine.answer = {"lines": ["GET /a -> 200", "GET /b -> 500"]}
    assert run(browser, "browser_read", {"what": "network", "filter": "500"}).data == {"lines": ["GET /b -> 500"], "count": 1}


def test_the_first_sentence_of_each_tool_says_what_it_can_do(browser):
    assert all(tool.defer_to_model for tool in tools(browser).values())
    first = {name: _stub_description(tool.description) for name, tool in tools(browser).items()}
    assert "phone" in first["browser_act"] and "dark mode" in first["browser_act"] and "fetch()" in first["browser_eval"]
    assert "console" in first["browser_read"] and not any(text.endswith("...") for text in first.values())


def test_without_browser_support_nobody_is_asked_and_nothing_opens(browser):
    # Asked first, a person who allows it, or reruns with --allow, only then learns that it cannot work.
    (way_in,) = browser_tools(browser, unavailable="Browser support is not installed.")
    assert way_in.name == "browser_open" and way_in.defer_to_model
    for target in (OWN, OTHER, SITE):
        result, asked = authorize(browser, "browser_open", target, tool=way_in)
        assert result.decision == "allow" and not asked
        assert way_in.call(target, SimpleNamespace(is_cancelled=lambda: False)).err == "Browser support is not installed."
    assert not browser._engine.requests


def test_missing_browser_support_is_explained_without_inviting_an_install(monkeypatch):
    monkeypatch.setattr(engine.sys, "platform", "linux")
    monkeypatch.setattr(engine, "browser_available", lambda: False)
    assert "Do not install it yourself" in engine.why_unavailable() and engine.INSTALL_HINT in engine.why_unavailable()
    monkeypatch.setattr(engine, "browser_available", lambda: True)
    assert not engine.why_unavailable()
    monkeypatch.setattr(engine.sys, "platform", "win32")
    assert "macOS and Linux only" in engine.why_unavailable()


def test_an_engine_error_reaches_the_model_as_text(browser, monkeypatch):
    def broken(*_args, **_options):
        raise BrowserError("The browser stopped.")
    monkeypatch.setattr(browser._engine, "request", broken)
    assert run(browser, "browser_read", {}).err == "The browser stopped."


def test_an_action_names_its_element_for_the_reader(browser):
    run(browser, "browser_open", OWN)
    browser._engine.answer = {"page": "x", "target": 'button "Add"'}
    result = run(browser, "browser_act", {"action": "click", "ref": "e7"})
    assert result.display == {"subject": 'click button "Add"'} and "target" not in result.data
    browser._engine.answer = {"page": "x", "target": ""}
    assert run(browser, "browser_act", {"action": "press", "text": "Enter"}).display is None


@pytest.mark.parametrize("line, ref, expected", [
    ('- button "Add" [ref=e7] [cursor=pointer]', "e7", 'button "Add"'),
    ('- textbox "What" [active] [ref=e6]: milk', "e6", 'textbox "What"'),
    ("- generic [ref=e5]: Buy milk", "e5", 'generic "Buy milk"'),
    ("- checkbox [ref=e13]", "e13", "checkbox"),
    ("""- 'link "a: \\"b\\"" [ref=e3]':""", "e3", 'link "a: \\"b\\""'),
    ('- button "Add" [ref=e71]', "e7", ""),
])
def test_an_element_is_named_as_in_the_page_text(line, ref, expected):
    pytest.importorskip("playwright")
    from wright.infrastructure.browser import worker

    assert worker._described(f"- main [ref=e1]:\n  {line}\n  - link [ref=e99]: more", ref) == expected

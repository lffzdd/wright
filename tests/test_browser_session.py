"""What a conversation's browser may reach, and what its tools ask and answer. No real browser."""

import base64
from types import SimpleNamespace

import pytest

from wright.application.browser.session import BrowserSession, local_origin
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.domain.gateway.browser import BrowserError
from wright.domain.gateway.execution import ExecutionPath
from wright.domain.model.tool import ToolCall
from wright.domain.policy.permission.resolver import PermissionPolicy
from wright.domain.policy.permission.scope import AccessScope
from wright.domain.policy.permission.settings import PermissionRule, PermissionSettings
from wright.domain.policy.permission.types import InvocationIdentity, PermissionResponse
from wright.domain.protocol import _stub_description
from wright.infrastructure.tools.browser_tools import browser_tools


class Engine:
    def __init__(self, decider):
        self.decider, self.requests, self.answer, self.wants, self.closed = decider, [], {}, [], False

    def request(self, operation, arguments, *, timeout, cancelled):
        self.requests.append((operation, arguments))
        for host, port in self.wants:
            self.decider.decide(host, port, private=True)
        return {"news": [], "requested": [f"http://{host}:{port}/x" for host, port in self.wants], **self.answer}

    def close(self):
        self.closed = True


@pytest.fixture
def served():
    return {5173}


@pytest.fixture
def browser(served):
    return BrowserSession(Engine, lambda: frozenset(served))


def tools(browser):
    return {tool.name: tool for tool in browser_tools(browser)}


def run(browser, name, args, **capabilities):
    runtime = SimpleNamespace(
        is_cancelled=lambda: False, tool_call_id="c1",
        capabilities=SimpleNamespace(scope=SimpleNamespace(run_id="r"), artifacts=None, **capabilities),
    )
    if "store" in capabilities:
        runtime.capabilities.artifacts = capabilities["store"]
    return tools(browser)[name].call(args, runtime)


@pytest.mark.parametrize("url", [
    "https://example.com", "http://localhost.example.com:5173", "file:///etc/hosts", "javascript:alert(1)", "localhost:5173",
    "http://10.0.0.1", "http://user:secret@localhost:5173", "http://127.0.0.1.nip.io", "http://[::ffff:10.0.0.1]:5173", "",
])
def test_only_pages_of_this_computer_open(browser, url):
    with pytest.raises(ValueError):
        browser.reaches_freely(url)
    assert not run(browser, "browser_open", {"url": url}).ok
    assert browser._engine.requests == []


def test_origins():
    assert local_origin("http://localhost") == ("localhost", 80)
    assert local_origin("https://app.localhost:8443/a?b#c") == ("app.localhost", 8443)
    assert local_origin("http://[::1]:3000/") == ("::1", 3000)


def test_the_proxy_lets_through_served_ports_while_they_are_served(browser, served):
    assert browser.decide("localhost", 5173, private=True) and browser.decide("::1", 5173, private=True)
    for host, port in (("localhost", 5432), ("example.com", 5173), ("192.168.1.4", 5173), ("example.com", 443)):
        assert not browser.decide(host, port, private=False)
    served.clear()
    assert not browser.still_allowed("localhost", 5173, private=True)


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


def authorize(browser, name, args, *, rules=(), deny=(), choice="deny", **modes):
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
        ToolCall(name, args, "c1"), tools(browser)[name], backend=Paths(), scope=AccessScope("/project"),
        identity=InvocationIdentity("s"), session_rules=tuple(rules), **modes,
    )
    return result, asked


OWN, OTHER = {"url": "http://localhost:5173/a"}, {"url": "http://localhost:8080/admin"}


def test_own_pages_open_without_a_question(browser):
    for name, args in (("browser_open", OWN), ("browser_act", {"action": "click", "ref": "e1"}), ("browser_eval", {"script": "1"})):
        result, asked = authorize(browser, name, args)
        assert result.decision == "allow" and not asked


@pytest.mark.parametrize("mode", ["default", "acceptEdits", "auto", "bypass"])
def test_another_programs_page_is_always_asked_about(browser, mode):
    result, (prompt,) = authorize(browser, "browser_open", OTHER, permission_mode=mode)
    assert result.decision == "deny" and prompt.reason_code == "permission.other_page"
    assert prompt.http_target == OTHER["url"]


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
    assert browser._engine.requests == [("open", {"url": OWN["url"], "width": 390, "height": 844})]
    browser._engine.answer = {"lines": ["GET /a -> 200", "GET /b -> 500"]}
    assert run(browser, "browser_read", {"what": "network", "filter": "500"}).data == {"lines": ["GET /b -> 500"], "count": 1}


def test_the_model_learns_of_every_ability_without_a_search(browser):
    assert not tools(browser)["browser_open"].defer_to_model
    first = {name: _stub_description(tool.description) for name, tool in tools(browser).items()}
    assert "phone" in first["browser_act"] and "dark mode" in first["browser_act"] and "fetch()" in first["browser_eval"]
    assert "console" in first["browser_read"] and not any(text.endswith("...") for text in first.values())
    (way_in,) = browser_tools(browser, installed=False)
    assert way_in.name == "browser_open" and way_in.defer_to_model


def test_an_engine_error_reaches_the_model_as_text(browser, monkeypatch):
    def broken(*_args, **_options):
        raise BrowserError("The browser stopped.")
    monkeypatch.setattr(browser._engine, "request", broken)
    assert run(browser, "browser_read", {}).err == "The browser stopped."

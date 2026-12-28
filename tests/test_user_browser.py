"""The user's own browser: which websites the agent may use there, and what it is told. No real browser."""

import json
import os
import sys
from pathlib import Path

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from tests.test_browser_session import CLICK, OWN, SCRIPT, Engine, authorize, run
from wright.application.browser.browsers import Browsers
from wright.application.browser.session import BrowserSession
from wright.application.browser.user_browser import UserBrowser
from wright.domain.gateway.session_links import LinkError
from wright.domain.policy.permission.auto_review import reviewable_question
from wright.domain.policy.permission.rule_names import names_a_tool
from wright.domain.policy.permission.settings import (
    PermissionConfiguration,
    PermissionRule,
    PermissionSettings,
)
from wright.domain.policy.permission.user_sites import site_of, site_rule
from wright.infrastructure.browser import user_browser as relay_module
from wright.infrastructure.browser.extension_setup import ExtensionSetup, connections
from wright.infrastructure.browser.user_browser import Relay, UserBrowserEngine
from wright.interfaces.cli.browser import run_browser_command
from wright.interfaces.web.browser_routes import add_browser_routes

HUB = {"url": "https://github.com/me", "browser": "user"}


class UserEngine:
    def __init__(self, permitted):
        self.permitted, self.requests, self.front, self.running, self.answer = permitted, [], "", False, {}

    def request(self, operation, arguments, *, timeout, cancelled):
        self.requests.append((operation, arguments))
        self.running = True
        self.front = arguments.get("url", self.front)
        return {"front": self.front, "news": [], "requested": [], **self.answer}

    def close(self):
        self.running = False


@pytest.fixture
def rules():
    return {}


@pytest.fixture
def browser(rules):
    return Browsers(BrowserSession(Engine, lambda: frozenset({5173})), UserBrowser(UserEngine, lambda site: rules.get(site, "")))


def engine(browser):
    return browser._users._engine


def website(text, **values):
    return PermissionRule.website_grant(text) if not values else PermissionRule.from_persistent({"kind": "website", **values})


@pytest.mark.parametrize("mode", ["default", "acceptEdits", "auto", "bypass"])
def test_every_mode_asks_about_a_website_in_the_users_browser(browser, mode):
    # Neither the tool, nor the host for commands, nor a link of the user's opens it.
    others = (PermissionRule("browser_open"), PermissionRule.host_grant("github.com", 0))
    result, (prompt,) = authorize(browser, "browser_open", HUB, permission_mode=mode, rules=others)
    assert result.decision == "deny" and prompt.reason_code == "permission.user_site"
    assert dict(prompt.reason_params)["site"] == "github.com"
    assert {choice.id for choice in prompt.choices} == {
        "allow_once", "allow_session_website", "allow_project_website", "allow_user_website", "deny"}


def test_nobody_answers_for_the_user():
    assert not reviewable_question("permission.user_site")


def test_a_rule_for_the_website_opens_it_and_nothing_else(browser):
    rule = (website("github.com"),)
    assert authorize(browser, "browser_open", HUB, rules=rule)[0].decision == "allow"
    for url in ("https://gist.github.com/x", "https://github.com.evil.example/", "http://localhost:5173/"):
        assert authorize(browser, "browser_open", {**HUB, "url": url}, rules=rule)[0].decision == "deny"
    assert authorize(browser, "browser_open", {**HUB, "url": "https://gist.github.com/x"}, rules=(website("*.github.com"),))[0].decision == "allow"
    # The other way round, it opens nothing in the agent's own browser.
    assert authorize(browser, "browser_open", {"url": HUB["url"]}, rules=rule)[1][0].reason_code == "permission.website"
    result, asked = authorize(browser, "browser_open", HUB, rules=rule, deny=["user_browser(github.com)"])
    assert result.decision == "deny" and not asked


def test_approved_once_it_holds_until_another_website_is_opened(browser):
    assert run(browser, "browser_open", HUB).ok
    for name, args in (("browser_act", CLICK), ("browser_read", {}), ("browser_screenshot", {})):
        result, asked = authorize(browser, name, args)
        assert result.decision == "allow" and not asked
    assert authorize(browser, "browser_eval", SCRIPT)[1][0].reason_code == "permission.website_script"
    assert authorize(browser, "browser_eval", SCRIPT, permission_mode="bypass")[0].decision == "allow"
    assert authorize(browser, "browser_open", {**HUB, "url": "https://www.github.com/other"})[0].decision == "allow"
    run(browser, "browser_open", {**HUB, "url": "https://mail.example/"})
    assert authorize(browser, "browser_open", HUB)[0].decision == "deny"


def test_a_permission_taken_back_holds_from_the_next_step(browser, rules):
    rules["github.com"] = "allow"
    assert run(browser, "browser_open", HUB).ok and run(browser, "browser_read", {}).ok
    del rules["github.com"]
    before = len(engine(browser).requests)
    for name, args in (("browser_read", {}), ("browser_act", CLICK), ("browser_eval", SCRIPT)):
        assert "has not allowed" in run(browser, name, args).err
    assert len(engine(browser).requests) == before and not engine(browser).permitted(HUB["url"])


def test_a_page_of_another_website_waits_for_the_user(browser):
    run(browser, "browser_open", HUB)
    engine(browser).answer = {"page": "secret"}
    engine(browser).front = "https://bank.example/home"
    data = run(browser, "browser_act", CLICK).data
    assert set(data) == {"url", "note"} and "browser=user" in data["note"]
    assert "bank.example" in run(browser, "browser_read", {}).err
    # Once allowed, the page is shown as it is, not loaded again.
    assert run(browser, "browser_open", {**HUB, "url": "https://bank.example/home"}).data["page"] == "secret"
    assert engine(browser).requests[-1] == ("view", {})


def test_the_two_browsers_stay_apart(browser):
    run(browser, "browser_open", HUB)
    assert "user_browser" in browser_access(browser, "browser_read")
    run(browser, "browser_open", OWN)
    assert browser_access(browser, "browser_read") == {"operate_page"}
    assert not run(browser, "browser_open", {"url": "report.html", "browser": "user"}).ok


def browser_access(browser, name):
    from tests.test_browser_session import tools
    return tools(browser)[name].describe_access({}).operations


def test_rules_are_written_by_name_and_kept():
    for text, shown in (("user_browser(www.GitHub.com)", "github.com"), ("user_browser(*.x.org)", "*.x.org"), ("user_browser(*)", "*"),
                        ("user_browser", "*")):
        rule = PermissionRule.parse(text)
        assert rule.kind == "website" and rule.display_target("") == shown and names_a_tool(rule)
        assert PermissionRule.from_persistent(rule.to_persistent()).display_target("") == shown
    for text in ("user_browser(https://x.org/a)", "user_browser(x.org/a)", "user_browser()"):
        with pytest.raises(ValueError):
            PermissionRule.parse(text)


def test_what_the_rules_say_about_a_website():
    settings = PermissionConfiguration.from_settings(PermissionSettings.from_dict({"version": 2, "permissions": {
        "allow": ["user_browser(*)"], "ask": ["user_browser(mail.example)"], "deny": ["user_browser(bank.example)", "network(evil.example)"]}}))
    assert [site_rule(site, settings) for site in ("github.com", "mail.example", "bank.example", "evil.example")] == [
        "allow", "ask", "deny", "deny"]
    assert site_rule("github.com", None) == "" and site_rule("github.com", None, (website("github.com"),)) == "allow"
    assert [site_of(url) for url in ("https://www.X.org:8443/a", "about:blank", "file:///etc", "chrome://settings")] == ["x.org", "", "", ""]


# The way to the browser ---------------------------------------------------------


class Channel:
    """The extension's end, which answers every command with its own name."""

    def __init__(self):
        self.sent = []

    def send(self, message):
        self.sent.append(message)

    def receive(self, timeout=None):
        raise LinkError("ended")

    def close(self):
        pass


@pytest.fixture
def relay(monkeypatch):
    allowed = {"https://ok.example/"}
    found = Relay(Channel(), lambda url: url in allowed)
    found.told, found.allowed = [], allowed
    monkeypatch.setattr(found, "_tell", found.told.append)
    found._attached("tab-7", 7, {"targetId": "T", "url": "about:blank"})
    yield found
    found.close()


def ask(relay, method, session="tab-7", **params):
    before = len(relay._channel.sent)
    relay._asked({"id": 1, "method": method, "params": params, "sessionId": session})
    return relay._channel.sent[before:]


def navigate(relay, url, session=None, **frame):
    relay._happened({"event": "page", "tab": 7, "session": session, "method": "Page.frameNavigated",
                     "params": {"frame": {"id": "F", "url": url, **frame}}})


READS = ("Runtime.evaluate", "Runtime.callFunctionOn", "Page.captureScreenshot", "Input.dispatchMouseEvent", "DOM.getDocument",
         "Network.getResponseBody", "Something.new")


def test_nothing_of_a_website_that_is_not_allowed_gets_through(relay):
    navigate(relay, "https://ok.example/")
    assert all(ask(relay, method) for method in READS)
    navigate(relay, "https://other.example/")
    assert not any(ask(relay, method) for method in READS)
    assert ask(relay, "Page.enable") and not ask(relay, "Page.navigate", url="https://other.example/")
    relay._happened({"event": "page", "tab": 7, "method": "Runtime.consoleAPICalled", "params": {"args": ["secret"]}})
    assert "secret" not in json.dumps(relay.told)
    # A frame inside does not speak for the page.
    navigate(relay, "https://ok.example/", parentId="F0")
    assert not ask(relay, "Runtime.evaluate")
    navigate(relay, "https://ok.example/")
    relay.allowed.clear()
    assert not ask(relay, "Runtime.evaluate")


def test_a_frame_of_another_website_is_closed_by_itself(relay):
    navigate(relay, "https://ok.example/")
    relay._happened({"event": "page", "tab": 7, "method": "Target.attachedToTarget", "params": {
        "sessionId": "S", "targetInfo": {"targetId": "F2", "type": "iframe", "url": "https://other.example/"}}})
    assert not ask(relay, "Runtime.evaluate", session="S") and relay.hidden == {"other.example"}
    navigate(relay, "https://ok.example/", session="S", id="F3", parentId="F2")
    assert not ask(relay, "Runtime.evaluate", session="S")
    assert ask(relay, "Runtime.evaluate")


def test_sign_ins_are_never_handed_out(relay):
    navigate(relay, "https://ok.example/")
    for method in ("Network.getCookies", "Network.getAllCookies", "Storage.getCookies", "Browser.close"):
        assert not ask(relay, method)
    relay._asked({"id": 2, "method": "Storage.getCookies", "params": {}})
    assert relay._channel.sent == [] or all(message["params"]["method"] != "Storage.getCookies" for message in relay._channel.sent)
    assert not ask(relay, "Page.addScriptToEvaluateOnNewDocument", source="steal()")


def test_only_tabs_of_its_own_answer(relay):
    assert not ask(relay, "Page.enable", session="tab-8")
    relay._happened({"event": "closed", "tab": 7})
    assert not ask(relay, "Page.enable")


# Setting it up --------------------------------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="not available on Windows yet")
def test_the_extension_is_set_up_and_removed(tmp_path):
    profile = tmp_path / ("Library/Application Support/Google/Chrome" if sys.platform == "darwin" else ".config/google-chrome")
    profile.mkdir(parents=True)
    setup = ExtensionSetup(tmp_path)
    assert setup.state().browsers == ()
    state = setup.install()
    assert state.browsers == ("Chrome",) and state.connected == ()
    (manifest,) = (profile / "NativeMessagingHosts").glob("*.json")
    told = json.loads(manifest.read_text())
    assert told["allowed_origins"] == [f"chrome-extension://{relay_module_id()}/"]
    launcher = setup.folder.parent / "connect"
    assert told["path"] == str(launcher) and launcher.stat().st_mode & 0o777 == 0o700
    assert (setup.folder / "background.js").is_file()
    setup.remove()
    assert not manifest.exists() and not setup.folder.exists() and not launcher.exists()


def relay_module_id():
    """The id a browser gives the extension, worked out from the key in its manifest."""
    import base64
    import hashlib

    from wright.infrastructure.browser.extension_setup import EXTENSION_ID, SOURCE
    key = base64.b64decode(json.loads((SOURCE / "manifest.json").read_text())["key"])
    ident = "".join(chr(97 + int(digit, 16)) for digit in hashlib.sha256(key).hexdigest()[:32])
    assert ident == EXTENSION_ID
    return ident


@pytest.mark.skipif(sys.platform == "win32", reason="not available on Windows yet")
def test_without_a_connected_browser_the_user_is_told_what_to_do():
    assert connections() == []
    with pytest.raises(relay_module.BrowserError, match="wright browser setup"):
        UserBrowserEngine(lambda _url: True)._reach()


# Setting it up ------------------------------------------------------------------


@pytest.fixture
def own_home(tmp_path, monkeypatch):
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / ".wright"))
    monkeypatch.setattr("sys.platform", "linux")
    (tmp_path / ".config" / "google-chrome").mkdir(parents=True)
    return tmp_path


@pytest.mark.skipif(os.name == "nt", reason="macOS and Linux only")
def test_the_settings_page_sets_the_browser_up_and_takes_it_back(own_home):
    app, router = FastAPI(), APIRouter()
    add_browser_routes(router, Depends(lambda: None))
    app.include_router(router)
    client = TestClient(app)
    assert client.get("/settings/browser").json()["browsers"] == []
    view = client.post("/settings/browser").json()
    assert view["browsers"] == ["Chrome"] and view["connected"] == []
    assert (Path(view["folder"]) / "manifest.json").is_file()
    assert client.delete("/settings/browser").json()["browsers"] == []


@pytest.mark.skipif(os.name == "nt", reason="macOS and Linux only")
def test_the_command_sets_the_browser_up_and_takes_it_back(own_home, capsys):
    assert run_browser_command([]) == 0 and "wright browser setup" in capsys.readouterr().out
    assert run_browser_command(["setup"]) == 0
    assert str(own_home / ".wright" / "browser" / "extension") in capsys.readouterr().out
    assert run_browser_command(["remove"]) == 0
    assert run_browser_command([]) == 0 and "wright browser setup" in capsys.readouterr().out

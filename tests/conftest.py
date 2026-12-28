"""Tests never read or modify the developer's real permission state."""

import os
import sys
from pathlib import Path

import pytest

from wright.interfaces.i18n import set_locale


@pytest.fixture(scope="session", autouse=True)
def never_the_real_home(tmp_path_factory):
    """What a test falls back to when ``monkeypatch.undo()`` also takes its own Wright home away."""
    if os.name == "nt" and os.getenv("WRIGHT_SANDBOX_INTEGRATION") == "1":
        yield
        return
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("WRIGHT_HOME", str(tmp_path_factory.mktemp("wright-state")))
        yield


@pytest.fixture(autouse=True)
def the_environment_stays_as_it_was():
    """``load_env`` and code like it write to ``os.environ`` themselves, which ``monkeypatch`` does not undo."""
    before = dict(os.environ)
    yield
    if assembly := sys.modules.get("wright.application.composition.runtime"):
        assembly._env_project = None
    for name in os.environ.keys() - before.keys():
        del os.environ[name]
    os.environ.update(before)


@pytest.fixture(autouse=True)
def isolated_permission_state(the_environment_stays_as_it_was, tmp_path, monkeypatch, request):
    if os.name == "nt" and request.node.get_closest_marker("native_sandbox") and os.getenv("WRIGHT_SANDBOX_INTEGRATION") == "1":
        return
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "wright-state"))
    monkeypatch.setenv("WRIGHT_UPDATE_CHECK", "0")
    monkeypatch.delenv("WRIGHT_PERMISSION_CONFIG", raising=False)


@pytest.fixture(autouse=True)
def never_the_real_keychain(monkeypatch):
    """Keys of a test go to its own ``.env``, unless it brings a keychain."""
    from wright.infrastructure.config import keychain

    monkeypatch.setattr(keychain, "system_keychain", lambda: None)


@pytest.fixture
def asks_first(monkeypatch):
    """New permission files start in ``default`` mode, for tests of the questions themselves."""
    from wright.infrastructure.config import permission_store

    shipped = permission_store.packaged_permission_document
    monkeypatch.setattr(permission_store, "packaged_permission_document", lambda: {**shipped(), "mode": "default"})


@pytest.fixture(autouse=True)
def isolated_temporary_folders(tmp_path_factory, monkeypatch):
    """Sessions of a test leave nothing in the account's real temporary folder."""
    from wright.core import temp_files

    root = tmp_path_factory.getbasetemp().resolve()
    monkeypatch.setattr(temp_files, "_parent", lambda: root)
    monkeypatch.setenv("TMPDIR", str(root))  # for a Wright that the test starts


@pytest.fixture(autouse=True)
def installed_windows_sandbox(monkeypatch, isolated_permission_state):
    """CI installs Microsoft MXC once; each test otherwise has an empty Wright home."""
    home = os.getenv("WRIGHT_TEST_SANDBOX_HOME")
    if os.name != "nt" or not home:
        return
    from wright.infrastructure.runtime import windows_sandbox

    monkeypatch.setattr(windows_sandbox, "runtime_dir", lambda: Path(home) / "sandbox" / "windows")


@pytest.fixture(autouse=True)
def test_files_keep_their_line_endings(monkeypatch):
    """Tests compare bytes, so the text they write must not become CRLF on Windows.

    Only calls made by test code change; Wright itself keeps its real behaviour.
    """
    if os.name != "nt":
        return
    tests, original = str(Path(__file__).parent), Path.write_text

    def write_text(self, data, encoding=None, errors=None, newline=None):
        if newline is None and sys._getframe(1).f_code.co_filename.startswith(tests):
            newline = "\n"
        return original(self, data, encoding=encoding, errors=errors, newline=newline)

    monkeypatch.setattr(Path, "write_text", write_text)


@pytest.fixture(autouse=True)
def no_session_title_queries(monkeypatch):
    """Session naming is an extra model call; tests that count calls opt in explicitly."""
    monkeypatch.setenv("WRIGHT_AUTO_TITLE", "0")


@pytest.fixture(autouse=True)
def the_clipboard_stays_as_it_is(monkeypatch):
    """What the person at this computer has copied is not a test's to replace."""
    from wright.infrastructure.runtime import clipboard

    monkeypatch.setattr(clipboard, "_commands", lambda _environment: [])
    monkeypatch.setattr(clipboard, "_image_commands", lambda _environment: [])


@pytest.fixture(autouse=True)
def no_language_servers(monkeypatch):
    """Whether a computer has pyright must not change what a test sees."""
    monkeypatch.setenv("WRIGHT_CHECK_EDITS", "0")


@pytest.fixture(autouse=True)
def no_background_model_lists(monkeypatch, request):
    """Stale model lists are fetched in the background; tests never reach real providers."""
    if request.node.get_closest_marker("background_model_lists"):
        return
    from wright.application.models.directory import ModelDirectory

    monkeypatch.setattr(ModelDirectory, "refresh_stale_in_background", lambda self, llm: None)


@pytest.fixture(autouse=True)
def no_live_models_dev(monkeypatch):
    """Tests never hit the real models.dev endpoint unless they pass a mock httpx client."""
    from wright.domain.model.llm.metadata import MetadataFetchResult
    from wright.infrastructure.llm.models_dev import ModelsDevFetcher

    original = ModelsDevFetcher.fetch

    def guarded(self, *, etag: str = ""):
        if self._http is None:
            return MetadataFetchResult("error", error="disabled in tests")
        return original(self, etag=etag)

    monkeypatch.setattr(ModelsDevFetcher, "fetch", guarded)


@pytest.fixture(autouse=True)
def public_test_resolver(monkeypatch, request):
    """HTTP tools check where a host resolves; tests use fake public hosts."""
    if request.node.get_closest_marker("real_resolver"):
        return
    from wright.infrastructure.runtime import network

    monkeypatch.setattr(network, "resolve_addresses", lambda host, port: ["93.184.215.14"])


@pytest.fixture(autouse=True)
def clear_web_tool_caches():
    from wright.infrastructure.tools.web_fetch import clear_web_fetch_cache
    from wright.infrastructure.tools.web_search import clear_web_search_cache

    clear_web_fetch_cache()
    clear_web_search_cache()
    yield
    clear_web_fetch_cache()
    clear_web_search_cache()


@pytest.fixture(autouse=True)
def _english_interface(monkeypatch):
    """The interface language belongs to the process; a test that changes it must not affect the next one.

    A Wright that a test starts would otherwise speak the language of the machine.
    """
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    yield
    set_locale("en")

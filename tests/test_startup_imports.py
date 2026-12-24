"""What each entry point may import: starting Wright stays fast only while these lists hold.

The checks look at ``sys.modules`` in a fresh interpreter, so they do not
depend on how fast the machine is. A failure names the module; find who imports
it with ``python -X importtime -c "import wright.launch"``.
"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from tests.paths import SRC_ROOT
from wright.core.lazy_import import lazy_module
from wright.infrastructure.llm.llm import load_sdk

MODEL_SDKS = {"openai", "anthropic"}
# Needed only for an MCP server, a PDF, an image, a tool call, a web request or a watched folder.
ON_FIRST_USE = {"mcp", "pypdf", "PIL", "jsonschema", "httpx", "watchfiles", "jwt", "cryptography"}
INTERFACES = {"textual", "prompt_toolkit", "fastapi", "starlette", "uvicorn"}
SCHEMAS = {"pydantic", "pydantic_core"}
EVERYTHING_HEAVY = MODEL_SDKS | ON_FIRST_USE | INTERFACES | SCHEMAS | {"rich", "yaml", "sqlite3", "asyncio"}


def _modules_after(code: str, tmp_path) -> set[str]:
    """The modules a fresh interpreter holds after ``code``, whose own output is dropped."""
    script = (
        "import contextlib, io, json, sys\n"
        f"sys.path.insert(0, {str(SRC_ROOT)!r})\n"
        "with contextlib.redirect_stdout(io.StringIO()), contextlib.suppress(SystemExit):\n"
        f"    exec({code!r})\n"
        "print(json.dumps(sorted(sys.modules)))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stderr
    return set(json.loads(result.stdout))


@pytest.mark.parametrize("flag", ["--version", "--help"])
def test_version_and_help_load_no_part_of_the_agent(flag, tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    modules = _modules_after(f"sys.argv = ['wright', {flag!r}]; from wright.main import main; main()", tmp_path)
    assert "wright.interfaces.cli.args" in modules
    assert modules & EVERYTHING_HEAVY == set()
    assert "wright.launch" not in modules
    assert [name for name in modules if name.startswith("wright.infrastructure")] == []


@pytest.mark.parametrize(("entry", "allowed"), [
    ("wright.interfaces.oneshot", set()),
    ("wright.interfaces.headless", set()),
    ("wright.interfaces.cli.console", {"prompt_toolkit", "rich"}),
    ("wright.interfaces.tui.app", {"textual", "rich"}),
    ("wright.interfaces.web.server", {"fastapi", "starlette", *SCHEMAS}),
])
def test_an_interface_loads_only_its_own_libraries(entry, allowed, tmp_path):
    modules = _modules_after(f"import wright.launch, {entry}", tmp_path)
    assert entry in modules
    heavy = MODEL_SDKS | ON_FIRST_USE | INTERFACES | SCHEMAS | {"rich"}
    assert modules & heavy <= allowed


def test_textual_is_not_loaded_before_the_terminal_is_configured(tmp_path):
    """Textual reads TEXTUAL_DRIVER on import, so choosing it later has no effect."""
    modules = _modules_after("import wright.launch, wright.interfaces.tui.terminal", tmp_path)
    assert "textual" not in modules


def test_a_missing_library_is_reported_when_it_is_declared():
    with pytest.raises(ModuleNotFoundError, match="No module named 'wright_no_such_library'"):
        lazy_module("wright_no_such_library.part")


def test_a_broken_library_reports_its_own_error_on_first_use(tmp_path, monkeypatch):
    (tmp_path / "wright_broken_library.py").write_text("raise ImportError('needs libfoo 3')\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    library = lazy_module("wright_broken_library")
    with pytest.raises(ImportError, match="needs libfoo 3"):
        _ = library.Client


RACE = """
import threading
from wright.core.lazy_import import lazy_module
uses = [
    lambda: lazy_module("mcp").ClientSession, lambda: lazy_module("mcp.types").Tool,
    lambda: lazy_module("mcp.client.stdio").stdio_client, lambda: lazy_module("mcp.client.stdio").StdioServerParameters,
    lambda: lazy_module("httpx").Client(trust_env=False), lambda: lazy_module("anyio").run,
]
start, failed = threading.Barrier(len(uses)), []
def use(it):
    start.wait()
    try:
        it()
    except BaseException as exc:
        failed.append(repr(exc))
threads = [threading.Thread(target=use, args=(it,)) for it in uses]
for thread in threads: thread.start()
for thread in threads: thread.join()
raise SystemExit("\\n".join(failed))
"""


def test_threads_may_use_libraries_for_the_first_time_at_once():
    runs = [subprocess.Popen([sys.executable, "-c", RACE], stderr=subprocess.PIPE, text=True) for _ in range(3)]
    assert [run.communicate(timeout=60)[1].strip() for run in runs] == ["", "", ""]


@pytest.mark.parametrize("transport", ["chat", "responses", "messages"])
def test_the_sdk_of_every_protocol_can_be_loaded_ahead(transport):
    load_sdk(transport)

"""Everything Wright imports has to be declared, or a fresh installation lacks what the test tools bring along here."""

from __future__ import annotations

import ast
import re
import sys
from importlib.metadata import PackageNotFoundError, packages_distributions, requires
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Offered by an extra or by the system, and looked for before it is used.
OPTIONAL = {"playwright"}
# Part of Python since 3.11; ``tomli`` stands in before.
NEWER_PYTHON = {"tomllib"}


def _imported() -> dict[str, str]:
    found: dict[str, str] = {}
    for path in (ROOT / "src" / "wright").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                names = [node.module]
            elif isinstance(node, ast.Call) and getattr(node.func, "id", "") == "lazy_module" and isinstance(node.args[0], ast.Constant):
                names = [str(node.args[0].value)]
            for name in names:
                if (path.parent / f"{name}.py").is_file():
                    continue  # a script that runs beside its own modules
                found.setdefault(name.partition(".")[0], str(path.relative_to(ROOT)))
    return found


def _name(text: str) -> str:
    return re.sub(r"[-_.]+", "-", re.split(r"[\[<>=!~; ]", text)[0]).lower()


def _installed_with(declared: set[str]) -> set[str]:
    """The declared packages and everything they need themselves."""
    found: set[str] = set()
    waiting = list(declared)
    while waiting:
        name = waiting.pop()
        if name in found:
            continue
        found.add(name)
        try:
            needed = requires(name) or []
        except PackageNotFoundError:  # for another system
            continue
        waiting += [_name(item) for item in needed if "extra ==" not in item]
    return found


def test_what_is_imported_is_declared():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    section = re.search(r"^dependencies = \[\n(.*?)^\]", text, re.MULTILINE | re.DOTALL)
    assert section is not None
    declared = {_name(item) for item in re.findall(r'"([^"]+)"', section.group(1))}
    installed = _installed_with(declared)
    distributions = packages_distributions()
    missing = {
        module: place for module, place in _imported().items()
        if module not in sys.stdlib_module_names and module not in OPTIONAL | NEWER_PYTHON and module != "wright"
        and not installed & {_name(name) for name in distributions.get(module, [module])}
    }
    assert missing == {}

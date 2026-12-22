"""YAML frontmatter at the top of a Markdown file, for skills and subagents.

The files may come from a repository nobody has reviewed, so anything the YAML
library trips over is reported as one error type instead of escaping the scan.
"""

from __future__ import annotations

import re
from typing import Any

import yaml


class FrontmatterError(ValueError):
    pass


class _UniqueKeyLoader(yaml.SafeLoader):
    """Safe YAML loader that rejects duplicate mapping keys."""


def _construct_unique_map(loader: yaml.SafeLoader, node: yaml.MappingNode) -> dict:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=False)
        if key in mapping:
            raise FrontmatterError(f"duplicate frontmatter key: {key}")
        mapping[key] = loader.construct_object(value_node, deep=False)
    return mapping


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_map,
)

_FRONTMATTER_RE = re.compile(
    r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*\r?\n?(.*)\Z",
    re.DOTALL,
)


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """The frontmatter mapping and the body below it."""
    match = _FRONTMATTER_RE.match(text)
    if not match:
        raise FrontmatterError("the file must start with YAML frontmatter (enclosed in ---)")
    raw, body = match.group(1), match.group(2)
    try:
        loaded = yaml.load(raw, Loader=_UniqueKeyLoader)
    except FrontmatterError:
        raise
    # Besides YAMLError: impossible dates, unhashable keys and very deep nesting.
    except (yaml.YAMLError, ValueError, TypeError, RecursionError) as exc:
        raise FrontmatterError(f"cannot parse frontmatter: {exc}") from exc
    if loaded is None:
        raise FrontmatterError("frontmatter is empty")
    if not isinstance(loaded, dict):
        raise FrontmatterError("frontmatter must be a mapping")
    return loaded, body


__all__ = ["FrontmatterError", "parse_frontmatter"]

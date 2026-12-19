"""Explicit, turn-local requests to look up another project's memory."""

from __future__ import annotations

import re
from collections.abc import Sequence

from ...model.memory import Space

# Match a direct lookup at the start of the request. A project mentioned in
# prose, a quotation or a request to search source files grants no access.
_ZH = r"^(?:请\s*)?(?:帮我\s*)?"
_LOOKUP = r"(?:搜索|检索|查找|查询|搜|查|看看)(?:一下|下|一查|一搜)?\s*"
_PROJECT = r"(?:项目|仓库)"
_MEMORY = r"\s*(?:里|中)?的?\s*(?:长期)?记忆(?=$|[，。！？,.!?:：\s]|里|中)"
_EN = r"^(?:please )?(?:search|check|look up|find) (?:the )?(?:memories|memory) (?:in|across|from) "
_ALL = re.compile(
    rf"{_ZH}(?:跨{_PROJECT}\s*{_LOOKUP}(?:(?:所有|全部){_PROJECT})?|"
    rf"{_LOOKUP}(?:所有|全部|其他|其它){_PROJECT}){_MEMORY}"
    rf"|{_EN}(?:(?:all|other) )?(?:projects|repos|repositories)(?=$|[.,!?:]| for\b| to\b)"
    r"|^(?:please )?search (?:across )?(?:all|other) (?:project|repo|repository) memor(?:y|ies)\b"
)
_NAMED = re.compile(
    rf"{_ZH}{_LOOKUP}([\w.:-]+?)\s*{_PROJECT}{_MEMORY}"
    rf"|{_EN}(?:the )?([\w.:-]+) (?:project|repo|repository)\b"
)
_EXCLUSION = re.compile(
    r"不要|排除|除了|别查|别搜|仅限|只查|只搜|\b(?:except|exclude|excluding|only|but|not)\b"
)


def requested_repo_spaces(text: str, spaces: Sequence[Space]) -> frozenset[str]:
    """Resolve only an explicit broad request or one unambiguous repo name."""
    request = " ".join(text.casefold().split())
    if _EXCLUSION.search(request):
        return frozenset()
    repos = [space for space in spaces if space.type == "repo"]
    if _ALL.match(request):
        return frozenset(space.id for space in repos)
    match = _NAMED.match(request)
    if not match:
        return frozenset()
    name = match[1] or match[2]
    if name in {"当前", "这个", "本", "该", "current", "this"}:
        return frozenset()
    matches = [
        space.id
        for space in repos
        if name in (space.name.casefold(), space.id.casefold())
    ]
    return frozenset(matches) if len(matches) == 1 else frozenset()

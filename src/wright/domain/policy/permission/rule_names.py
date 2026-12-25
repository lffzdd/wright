"""Rules that name no tool, and so never apply.

Such a rule stays as it is: guessing what it meant could allow or forbid
something nobody asked for. The person is told, because a deny rule that does
nothing looks like protection.
"""

from __future__ import annotations

from difflib import get_close_matches

from ...model.tool_names import (
    BUILTIN_TOOL_NAMES,
    LEGACY_TOOL_NAMES,
    canonical_tool_name,
)
from .settings import ANY_TOOL, PermissionRule, mcp_name_prefix

# Names other coding agents use for the same work.
_ELSEWHERE = {
    "agent": "spawn_agent", "bash": "shell", "multiedit": "edit", "notebookedit": "notebook_edit", "task": "spawn_agent",
    "webfetch": "web_fetch", "websearch": "web_search",
}
_MCP = "mcp__"


def names_a_tool(rule: PermissionRule) -> bool:
    """Whether a tool can have the rule's name. Which MCP tools exist is only known once their server runs."""
    name = rule.tool_name
    if name == ANY_TOOL:
        return rule.kind != "tool"
    if name.startswith(_MCP):
        if mcp_name_prefix(name):
            return True
        parts = name.split("__", 2)
        return len(parts) == 3 and all(parts) and not any(char in name for char in "*?[")
    return name in BUILTIN_TOOL_NAMES


def suggested_rule(rule: PermissionRule, effect: str) -> str:
    """What the rule probably meant, in a form that works here; empty when that is not clear."""
    text = rule_text(rule)
    name, bracket, rest = text.partition("(")
    meant = _meant(name.strip())
    if not meant or not bracket:
        return meant
    argument = rest.removesuffix(")").strip()
    if meant == "web_fetch" and argument.startswith("domain:"):
        meant, argument = "network", argument.removeprefix("domain:").strip()
    elif meant == "shell" and argument.endswith(":*"):
        argument = argument.removesuffix(":*") + " *"
    elif argument.startswith(("~", "//")):
        return ""  # paths Wright reads in another way
    suggestion = f"{meant}({argument})"
    try:
        parsed = PermissionRule.parse(suggestion, effect=effect)
    except (ValueError, TypeError):
        return ""
    return "" if parsed.unresolved else suggestion


def rule_for_run(text: str, effect: str) -> PermissionRule:
    """A rule written on the command line. Raises ValueError, with the likely meaning, for one that would do nothing."""
    rule = PermissionRule.parse(text, effect=effect)
    if not names_a_tool(rule):
        meant = suggested_rule(rule, effect)
        raise ValueError(f"no tool has this name; did you mean {meant}?" if meant else "no tool has this name")
    if effect == "allow":
        if rule.unresolved:
            raise ValueError("an allow rule cannot be limited this way; name the tool alone, or use shell(...) or network(...)")
        rule.validate_grant()
    return rule


def rule_text(rule: PermissionRule) -> str:
    """The rule as it was written."""
    return rule.legacy_text or (f"{rule.tool_name}({rule.subject_glob})" if rule.subject_glob else rule.tool_name)


def _meant(name: str) -> str:
    if name.startswith(_MCP):
        return ""
    lowered = name.lower().replace("-", "_")
    if lowered in _ELSEWHERE:
        return _ELSEWHERE[lowered]
    known = {*BUILTIN_TOOL_NAMES, *LEGACY_TOOL_NAMES}
    close = [lowered] if lowered in known else get_close_matches(lowered, sorted(known), n=1, cutoff=0.75)
    return canonical_tool_name(close[0]) if close else ""


__all__ = ["names_a_tool", "rule_for_run", "rule_text", "suggested_rule"]

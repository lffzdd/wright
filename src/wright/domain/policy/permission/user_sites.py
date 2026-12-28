"""Websites the agent may use in the person's own browser, where they are signed in.

A rule reads ``user_browser(github.com)``. It covers that website, with or
without ``www``, and nothing under it; ``*.github.com`` covers it and what is
under it, ``*`` every website. No other rule opens a website there: allowing
``browser_open`` or a network host was about the agent's own browser.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from .hosts import normalize_host
from .settings import MatchContext, PermissionConfiguration, PermissionRule

_ANY_BROWSER_TOOL = "browser_open"


def site_of(url: str) -> str:
    """The website of an address; empty when it is none."""
    try:
        parts = urlsplit(url)
        host = normalize_host(parts.hostname or "") if parts.scheme in {"http", "https"} else None
    except ValueError:
        return ""
    return (host or "").removeprefix("www.")


def site_rule(
    site: str, settings: PermissionConfiguration | None, session_rules: tuple[PermissionRule, ...] = (),
) -> str:
    """What the rules now in force say about a website: ``deny``, ``ask``, ``allow`` or, when none decides, nothing."""
    context = MatchContext(site=site, network_host=site)
    groups = (
        ("deny", settings.deny if settings is not None else ()),
        ("ask", settings.ask if settings is not None else ()),
        ("allow", (*session_rules, *(settings.allow if settings is not None else ()))),
    )
    for effect, rules in groups:
        if any(_covers(rule, effect, context) for rule in rules):
            return effect
    return ""


def _covers(rule: PermissionRule, effect: str, context: MatchContext) -> bool:
    # A host nobody may connect to is closed here as well; one that commands may reach is not open.
    if rule.kind != "website" and not (effect == "deny" and rule.is_host_rule):
        return False
    return rule.matches(_ANY_BROWSER_TOOL, context.site, effect=effect, context=context)


__all__ = ["site_of", "site_rule"]

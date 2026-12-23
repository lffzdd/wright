"""What a hook's "allow" and "ask" change in a permission decision."""

from types import SimpleNamespace

import pytest

import wright.domain.policy.permission.resolver as resolver


def _call(answer, *, in_scope=True):
    return SimpleNamespace(context=SimpleNamespace(hook_answer=answer), in_scope=in_scope)


def test_ask_and_allow():
    asked = resolver._hook_asks(_call(("ask", "production")))
    assert asked[0] == "ask" and asked[3] == "permission.hook_ask" and "production" in asked[1]
    assert resolver._hook_allows(_call(("allow", "")))[0] == "allow"
    assert resolver._hook_allows(_call(("allow", ""), in_scope=False)) is None
    assert resolver._hook_asks(_call(("", ""))) is None and resolver._hook_allows(_call(("ask", ""))) is None


@pytest.mark.parametrize("earlier", ["_ceiling", "_restrictions", "_publication", "_git_control", "_sandbox_network"])
def test_an_allowing_hook_comes_after_every_rule_that_refuses_or_asks(earlier):
    names = [stage.__name__ for stage in resolver._STAGES]
    assert names.index(earlier) < names.index("_hook_allows")
    assert names.index("_restrictions") < names.index("_hook_asks") < names.index("_allow_rules")

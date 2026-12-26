import sys

import pytest

from wright.interfaces.cli.args import parse_cli_args
from wright.interfaces.i18n import get_locale, set_locale


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("en", "Initialize native Shell isolation"),
        ("zh-CN", "初始化原生 Shell 隔离"),
    ],
)
def test_sandbox_cli_help_follows_interface_language(locale, expected, monkeypatch, capsys):
    previous_locale = get_locale()
    set_locale(locale)
    monkeypatch.setattr(sys, "argv", ["wright", "--help"])
    try:
        with pytest.raises(SystemExit) as exc:
            parse_cli_args()

        assert exc.value.code == 0
        help_text = capsys.readouterr().out
        assert expected in help_text
        assert "--sandbox-setup" in help_text
        assert "--sandbox-cleanup" in help_text
        assert "--sandbox-status" in help_text
        assert (
            "Shell isolation for a new conversation" in help_text
            if locale == "en"
            else "新会话使用的 Shell 隔离方式" in help_text
        )
    finally:
        set_locale(previous_locale)

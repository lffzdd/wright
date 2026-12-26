"""What /help and /permission say in a terminal."""

import pytest
from rich.cells import cell_len

from wright.application.session.controls import ControlAction
from wright.interfaces.command_names import COMMAND_GROUPS
from wright.interfaces.commands import control_text
from wright.interfaces.i18n import set_locale, t
from wright.interfaces.tui.slash import tui_command_catalog, tui_help_text


@pytest.mark.parametrize("language", ["en", "zh-CN"])
def test_help_lists_every_command_once_and_lines_up_the_descriptions(language):
    set_locale(language)
    lines = tui_help_text().split(t("tui.help.keys"))[0].splitlines()
    names = [line.split()[0] for line in lines if line.startswith("  /")]
    catalog = tui_command_catalog()
    assert sorted(names) == sorted({command.name for command in catalog} - {"/quit"})
    descriptions = {command.description for command in catalog} | {t("tui.command.own")}
    columns = {
        cell_len(line[:-len(text)]) for line in lines for text in descriptions if line.endswith(f"  {text}")
    }
    assert columns == {34}


def test_the_groups_of_help_only_name_commands_that_exist():
    known = {command.name for command in tui_command_catalog()}
    assert {name for _group, names in COMMAND_GROUPS for name in names} <= known


def test_a_permission_mode_has_the_name_it_has_elsewhere():
    set_locale("zh-CN")
    text = control_text(ControlAction("permission"), {"permission_mode": "default"}, {})
    assert text.startswith("权限模式：先询问（default）。")

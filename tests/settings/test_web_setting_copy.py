"""Settings shown in the Web console explain themselves in both languages."""

from __future__ import annotations

import re
from pathlib import Path

from wright.domain.model.settings import SETTING_SPECS

COPY = Path(__file__).parents[2] / "web" / "src" / "i18n.ts"


def test_every_labelled_setting_has_a_translated_hint():
    # A missing hint falls back to the server's English description.
    keys = re.findall(r'^  "(web\.setting\.[^"]+)":', COPY.read_text(encoding="utf-8"), re.MULTILINE)
    labelled = [spec.key for spec in SETTING_SPECS if f"web.setting.{spec.key}" in keys]
    assert "llm.fast_model" in labelled
    assert [key for key in labelled if keys.count(f"web.setting.{key}.hint") != 2] == []

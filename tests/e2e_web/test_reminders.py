"""A reminder on the page, whichever project or conversation is open."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from .conftest import ENABLED

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")

MAKE = """
import sys, time
from pathlib import Path
from wright.application.composition.stores import open_autonomy_store
from wright.domain.model.scheduling import TriggerSpec
store = open_autonomy_store(Path(sys.argv[1]), "project")
for text, ago in (("Push the code", 1), ("Water the plants", 7200)):
    store.create_job(name=text, prompt=text, trigger=TriggerSpec("once", run_at=time.time() - ago), action="notify")
store.materialize_due()
store.close()
"""


def test_a_reminder_stays_until_it_is_answered(stack, console):
    console.new_task()
    env = {**os.environ, "WRIGHT_HOME": str(stack.root / "home")}
    subprocess.run([sys.executable, "-c", MAKE, str(stack.workspace)], env=env, check=True)
    page = console.page
    shown = page.get_by_role("region", name="Reminders")
    shown.get_by_text("Push the code").wait_for()
    assert shown.get_by_text("Was due:", exact=False).count() == 1
    if target := os.environ.get("WRIGHT_E2E_SHOT"):
        page.wait_for_timeout(500)
        page.screenshot(path=target)
    plants = shown.locator(".reminder", has_text="Water the plants")
    plants.get_by_role("button", name="Later").click()
    page.get_by_role("menuitem", name="In an hour").click()
    plants.wait_for(state="detached")
    shown.get_by_role("button", name="Got it").click()
    page.reload()
    page.wait_for_timeout(2500)
    assert page.locator(".reminder").count() == 0

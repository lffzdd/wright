"""The model SDK is loaded ahead in the background, which must not get in the way of leaving."""

import subprocess
import sys
import time

import pytest

LEAVE = """
import sys, time
from pathlib import Path
from wright.application.composition import model_sdk

def load(_protocol):
    print("begun", flush=True)
    time.sleep(0.5)
    print("done", flush=True)

model_sdk.load_sdk = load
model_sdk.load_settings = lambda _root: type("S", (), {"llm": type("L", (), {"model": "m"})})
model_sdk.model_router = lambda _llm: type("R", (), {"route": lambda self, model: model})()
model_sdk.choose_protocol = lambda *_args: "chat"
model_sdk.preload_model_sdk(Path("."), delay=float(sys.argv[1]))
time.sleep(0.2)
"""


# Ending a thread inside a native extension aborts the whole process on Linux.
@pytest.mark.parametrize(("delay", "printed"), [("0", "begun\ndone\n"), ("60", "")])
def test_leaving_waits_only_for_a_load_that_has_begun(delay, printed):
    started = time.monotonic()
    left = subprocess.run([sys.executable, "-c", LEAVE, delay], capture_output=True, text=True, timeout=50)
    assert (left.returncode, left.stdout) == (0, printed), left.stderr
    assert time.monotonic() - started < 40

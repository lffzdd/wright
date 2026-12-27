"""A signal may arrive while the main thread waits for the same event."""

import signal
import subprocess
import sys

import pytest

_HELD = """
import signal, threading
from wright.interfaces.stop_signals import StopSignals
stop = threading.Event()
signals = StopSignals()
with stop._cond:  # what Event.wait holds for a moment
    signal.raise_signal(signal.{name})
signals.wait(stop)
print("ended")
"""


@pytest.mark.parametrize("name", ["SIGINT", "SIGTERM"])
def test_a_signal_ends_the_wait_while_the_event_is_locked(name):
    done = subprocess.run([sys.executable, "-c", _HELD.format(name=name)], capture_output=True, text=True, timeout=20)
    assert done.stdout.strip() == "ended", done.stderr


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a process without telling it")
def test_a_second_signal_kills_when_asked():
    script = (
        "import signal\nfrom wright.interfaces.stop_signals import StopSignals\n"
        "StopSignals(second_kills=True)\nsignal.raise_signal(signal.SIGTERM)\nprint('kept', flush=True)\n"
        "signal.raise_signal(signal.SIGTERM)\nprint('still here')\n"
    )
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=20)
    assert (done.returncode, done.stdout.strip()) == (-signal.SIGTERM, "kept")

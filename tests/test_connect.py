"""``wright connect`` against a stand-in for ssh. The real way in was walked with a Linux container."""

from __future__ import annotations

import json
import os
import socket
import sys

import pytest

from wright.interfaces.cli import connect
from wright.interfaces.cli.connect import run_connect_command
from wright.interfaces.i18n import t

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the stand-in is a script with a #! line")

# Answers the question for the console, and forwards by listening on the port of this side.
_SSH = '''#!{python}
import json, os, pathlib, socket, sys, time
here = pathlib.Path({folder!r})
arguments = sys.argv[1:]
with (here / "calls").open("a") as log:
    log.write(json.dumps(arguments) + "\\n")
if "-O" in arguments:
    sys.exit(0)
if "-N" not in arguments:
    answer = json.loads((here / "answer").read_text())
    print("Welcome to this server")
    print(answer["says"])
    sys.exit(answer["code"])
port = int(arguments[arguments.index("-L") + 1].split(":")[1])
listener = socket.socket()
listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
listener.bind(("127.0.0.1", port)); listener.listen()
drops = here / "drop"
while not drops.exists():
    time.sleep(0.02)
drops.unlink()
sys.exit(255)
'''


@pytest.fixture
def server(tmp_path, monkeypatch):
    program = tmp_path / "ssh"
    program.write_text(_SSH.format(python=sys.executable, folder=str(tmp_path)))
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    monkeypatch.setattr(connect, "_WAITS", (0.01,))

    def answers(says, code=0):
        (tmp_path / "answer").write_text(json.dumps({"says": says if isinstance(says, str) else json.dumps(says), "code": code}))

    return tmp_path, answers


def test_the_console_opens_here_and_again_after_a_break(server, monkeypatch, capsys):
    folder, answers = server
    answers({"url": "http://127.0.0.1:7001/#bootstrap=one", "version": "1"})
    opened = []

    def browser(address):
        opened.append(address)
        port = int(address.split(":")[2].split("/")[0])
        socket.create_connection(("127.0.0.1", port), timeout=5).close()
        if len(opened) == 2:
            raise KeyboardInterrupt  # the person has seen enough
        # The server is started anew: another port there, another token.
        answers({"url": "http://127.0.0.1:7002/#bootstrap=two", "version": "1"})
        (folder / "drop").touch()

    monkeypatch.setattr(connect.webbrowser, "open", browser)
    assert run_connect_command(["me@box"]) == 0
    ports = {address.split(":")[2].split("/")[0] for address in opened}
    assert len(ports) == 1  # the page that is open can go on
    assert [address.partition("#")[2] for address in opened] == ["bootstrap=one", "bootstrap=two"]
    calls = [json.loads(line) for line in (folder / "calls").read_text().splitlines()]
    forwards = [call[call.index("-L") + 1] for call in calls if "-N" in call]
    assert [item.split(":")[-1] for item in forwards] == ["7001", "7002"]
    assert all(call[call.index("--") + 1] == "me@box" for call in calls)
    said = capsys.readouterr()
    assert t("cli.connect.lost") in said.err and t("cli.connect.closed", host="me@box") in said.out


@pytest.mark.parametrize(("says", "code", "message"), [
    ("", 127, "cli.connect.not_installed"), ("", 255, "cli.connect.unreachable"),
    ("", 2, "cli.connect.too_old"), ("no json", 1, "cli.connect.not_started"),
])
def test_it_says_what_is_in_the_way(says, code, message, server, capsys):
    server[1](says, code)
    assert run_connect_command(["box", "--no-open"]) == 1
    assert capsys.readouterr().err.strip() == t(message, host="box")


def test_a_taken_port_is_said_before_anything_else(server, capsys):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        assert run_connect_command(["box", "--port", str(port)]) == 1
    assert capsys.readouterr().err.strip() == t("cli.connect.port_taken", port=port)
    assert not (server[0] / "calls").exists()

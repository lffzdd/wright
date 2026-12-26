"""Use Wright the way people do all day, with a real model, and check that a session behaves.

Not part of pytest: it needs network and uses the ChatGPT plan. ``coding_eval.py``
asks whether Wright solves a problem; this asks whether working with it holds up:
background commands that end while it works, Stop, messages sent meanwhile, loops,
rewinding, questions, a killed process.

    uv run python scripts/session_eval.py                 # every scenario once
    uv run python scripts/session_eval.py --runs 3 --jobs 6
    uv run python scripts/session_eval.py --scenarios stop_command,killed

Every scenario has a check of its own, and all of them these (see ``Person.close``):
a turn that starts ends exactly once, Stop takes effect at once, a stopped session
stays quiet, a reopened session shows what was on screen, no command outlives the
session, and Wright logs no error.

Results go to ``.wright/evals/session/``, one JSON file per call, with the
revision, so that two versions can be compared, and next to it a folder with the
workspace and the Wright home of every run that had a problem.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

RESULTS = ROOT / ".wright" / "evals" / "session"
RUN_SECONDS = 240
STOP_SECONDS = 3.0
QUIET_SECONDS = 6.0
TERMINAL = ("turn.completed", "turn.failed", "turn.cancelled")
KILLED = 9


class Failed(Exception):
    """What a person would complain about."""


class _Errors(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(f"{record.name}: {record.getMessage()}"[:300])


class Person:
    """Someone at one session: sends, waits, stops, answers, and looks at what is shown."""

    def __init__(self, workspace: Path, model: str, mode: str, *, resume: bool = False) -> None:
        self.workspace, self.model, self.mode = workspace, model, mode
        self.problems: list[str] = []
        self.answers: Callable[[dict[str, Any]], Any] | None = lambda _request: "allow_once"
        self.asked: list[dict[str, Any]] = []
        self.events: list[Any] = []
        self.happened = threading.Condition()
        self._open(resume)

    def _open(self, resume: bool) -> None:
        from wright.application.session.directory import SessionDirectory
        from wright.interfaces.cli.args import parse_cli_args
        from wright.interfaces.interaction import InteractionBroker
        from wright.interfaces.session_operations import session_operations
        from wright.interfaces.start_permissions import start_permissions

        sys.argv = ["wright", "--workspace", str(self.workspace), "--model", self.model, "--permission-mode", self.mode]
        args = parse_cli_args()
        args.start_permissions = start_permissions(args)
        self.directory = SessionDirectory(self.workspace, base_args=args, interface="eval", operations=session_operations)
        self.opened = self.directory.open(
            environment=args.environment, model=self.model, continue_latest=resume, interaction_broker=InteractionBroker(),
        )
        self.service = self.opened.service
        self.state = self.opened.runtime.session_state
        self.service.publisher.add_listener(self._on_event)

    def _on_event(self, event: Any) -> None:
        if event.type == "interaction.requested" and self.answers is not None:
            threading.Thread(target=self._answer, args=(event.payload,), daemon=True).start()
        with self.happened:
            self.events.append(event)
            self.happened.notify_all()

    def _answer(self, request: dict[str, Any]) -> None:
        self.asked.append(request)
        assert self.answers is not None
        self.service.respond_interaction(uuid4().hex, request["request_id"], self.answers(request))

    # What a person does.

    def send(self, text: str, **how: Any) -> str:
        from wright.interfaces.typed_input import send_typed

        command_id = uuid4().hex
        if how:
            self.service.submit(text, command_id, references=[], **how)
        else:
            send_typed(self.service, text, command_id)
        return command_id

    def say(self, text: str, seconds: float = 120) -> str:
        """Send a message, wait until everything it led to has ended, and return the last answer."""
        self.send(text)
        self.settle(seconds)
        return self.answer()

    def stop(self) -> None:
        """Stop everything. The turn has to end at once and nothing may start afterwards."""
        seen = len(self.events)
        started = time.monotonic()
        self.service.stop_all()
        self.until(lambda: self.service.is_evictable() or not self.service.busy, 30, "the end of the stopped turn")
        took = time.monotonic() - started
        if took > STOP_SECONDS:
            self.problems.append(f"Stop took {took:.1f}s")
        time.sleep(QUIET_SECONDS)
        if any(event.type == "turn.started" for event in self.events[seen:]):
            self.problems.append("a turn started after Stop")

    # What a person sees.

    def until(self, ready: Callable[[], Any], seconds: float, what: str) -> Any:
        deadline = time.monotonic() + seconds
        while not (found := ready()):
            if time.monotonic() > deadline:
                raise Failed(f"waited {seconds:.0f}s for {what}")
            with self.happened:
                self.happened.wait(0.05)
        return found

    def wait_for(self, kind: str, seconds: float = 60, since: int = 0, **payload: Any) -> Any:
        def found() -> Any:
            return next((event for event in list(self.events)[since:] if event.type == kind
                         and all(event.payload.get(key) == value for key, value in payload.items())), None)
        return self.until(found, seconds, f"{kind} {payload or ''}")

    def settle(self, seconds: float = 120) -> None:
        """Until nothing runs, and nothing starts by itself either."""
        deadline = time.monotonic() + seconds
        quiet = None
        while quiet is None or time.monotonic() - quiet < 0.6:
            if time.monotonic() > deadline:
                raise Failed(f"still working after {seconds:.0f}s: {self.service.unfinished_commands()}")
            time.sleep(0.05)
            if not self.service.is_finished():
                quiet = None
            elif quiet is None:
                quiet = time.monotonic()

    def shown(self) -> list[tuple]:
        """The conversation as the interfaces draw it."""
        from wright.application.workspace.timeline import project_timeline

        return [
            (item["kind"], item.get("role") or item.get("name") or "", str(item.get("status") or item.get("phase") or ""),
             str(item.get("text") or ""))
            for item in project_timeline(self.state)
        ]

    def answer(self) -> str:
        return next((text for kind, role, _, text in reversed(self.shown()) if kind == "text" and role == "assistant"), "")

    def tools(self) -> list[str]:
        return [event.payload["name"] for event in self.events if event.type == "tool.planned"]

    def commands(self) -> list[str]:
        return [str((event.payload.get("arguments") or {}).get("command", ""))
                for event in self.events if event.type == "tool.planned"]

    def file(self, name: str) -> str:
        path = self.workspace / name
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    # The end.

    def _check_turns(self) -> None:
        turns = [event.type for event in self.events if event.type == "turn.started" or event.type in TERMINAL]
        if any((kind == "turn.started") != (index % 2 == 0) for index, kind in enumerate(turns)) or len(turns) % 2:
            self.problems.append(f"turns do not start and end in turn: {turns}")
        for event in self.events:
            if event.type == "turn.failed":
                self.problems.append(f"a turn failed: {str(event.payload.get('error') or event.payload)[:200]}")

    def _shut(self) -> None:
        self.directory.shutdown()
        # Interfaces exit now. The last extraction for the memory may still wait for the model, but nothing else.
        if not self.opened.attached and self.service.runner.thread.is_alive():
            commands = self.opened.runtime.runtime_resources.commands
            if commands is not None and commands.has_live():
                self.problems.append("a command still ran when the interface was gone")
            self.until(lambda: not self.service.runner.thread.is_alive(), 60, "the session to close")
        time.sleep(0.3)
        for path in self.workspace.glob("*.pid"):
            with contextlib.suppress(ValueError, ProcessLookupError):
                os.kill(int(path.read_text()), 0)
                self.problems.append(f"{path.stem} still runs after the session was closed")
                os.kill(int(path.read_text()), signal.SIGKILL)

    def reopen(self) -> None:
        """Close Wright and continue the conversation later."""
        self._check_turns()
        before = self.shown()
        session = self.opened.session_id
        self._shut()
        self.events = []
        self._open(resume=True)
        after = self.shown()
        if self.opened.session_id != session or self.opened.attached:
            self.problems.append(f"went on with {'the old process of ' * self.opened.attached}{self.opened.session_id}, not {session}")
        if before != after:
            change = next((pair for pair in zip(before, after, strict=False) if pair[0] != pair[1]), (len(before), len(after)))
            self.problems.append(f"the reopened session shows something else: {str(change)[:400]}")

    def close(self) -> None:
        self.reopen()
        self._shut()


def need(condition: Any, complaint: str) -> None:
    if not condition:
        raise Failed(complaint)


def says(answer: str, *words: str) -> None:
    text = re.sub(r"(?<=\d),(?=\d{3})", "", answer).lower()
    missing = [word for word in words if word.lower() not in text]
    need(not missing, f"the answer lacks {missing}: {answer[:300]!r}")


@dataclass(frozen=True)
class Scenario:
    name: str
    play: Callable[[Person], None]
    files: dict[str, str] = field(default_factory=dict)
    mode: str = "bypass"
    # After the first part the process is killed; this goes on in a new one.
    later: Callable[[Person], None] | None = None


def script(name: str, seconds: int, last: str, code: int = 0) -> str:
    """A command that takes a while, prints as it goes and leaves its process id."""
    return (f"echo $$ > {name}.pid\nfor i in $(seq 1 {seconds}); do echo \"{name} step $i\"; sleep 1; done\n"
            f"echo '{last}'\nexit {code}\n")


SLOW = {"build.sh": script("build", 12, "artifact id: KITE-58"), "tests.sh": script("tests", 5, "FAILED test_login: expected 200, got 503", 1)}


def background(person: Person) -> None:
    answer = person.say(
        "Start `sh build.sh` and `sh tests.sh` in the background at the same time. While they run, write notes.md with "
        "one line: 'release notes'. When both are done, tell me the artifact id and which test failed, with the reason.")
    says(answer, "KITE-58", "test_login", "503")
    need("release notes" in person.file("notes.md"), "notes.md was not written")
    runs = [command for command in person.commands() if "build.sh" in command or "tests.sh" in command]
    need(len(runs) <= 2, f"ran them again: {runs}")


def told_later(person: Person) -> None:
    person.send("Start `sh build.sh` in the background and end your turn right away, without waiting for it. "
                "Once it is done, write the artifact id to id.txt.")
    person.wait_for("turn.completed")
    person.settle()
    need("KITE-58" in person.file("id.txt"), f"id.txt has {person.file('id.txt')!r}")


def stop_command(person: Person) -> None:
    person.send("Run `sh long.sh` in the foreground and tell me its last line.")
    person.until(lambda: person.file("long.pid"), 60, "the command")
    time.sleep(3)
    person.stop()
    with contextlib.suppress(ProcessLookupError):
        os.kill(int(person.file("long.pid")), 0)
        raise Failed("the command still runs after Stop")
    answer = person.say("I stopped it because it takes too long. Do not run it again. Which step had it reached? "
                        "Also create stopped.txt containing the word yes.")
    says(answer, "step")
    need(any(char.isdigit() for char in answer), f"does not know what the command had printed: {answer[:300]!r}")
    need("yes" in person.file("stopped.txt"), "stopped.txt was not written")
    need(sum("long.sh" in command and "cat" not in command for command in person.commands()) == 1, f"ran it again: {person.commands()}")


def stop_answer(person: Person) -> None:
    person.send("Without using tools, write a detailed 1500-word essay about the history of tea. Start with the word CAMELLIA.")
    person.until(lambda: sum(event.type == "content.delta" for event in list(person.events)) > 15, 60, "the first words")
    person.stop()
    need("CAMELLIA" in person.answer(), "what had been written is gone")
    says(person.say("Stop there. Which word did your essay start with? Only that word."), "CAMELLIA")


def stop_background(person: Person) -> None:
    person.send("Start `sh long.sh` in the background, then end your turn right away. Tell me when it is done.")
    person.wait_for("turn.completed")
    seen = len(person.events)
    task = person.until(person.service.background_tasks, 5, "the background task")[0]
    need(person.service.stop_background(task["id"])["stopped"], "it could not be stopped")
    time.sleep(QUIET_SECONDS)
    need(not any(event.type == "turn.started" for event in person.events[seen:]), "a turn started because I stopped the command")
    answer = person.say("Is long.sh still running? Answer yes or no first, then why.")
    need(answer.lower().lstrip("*").startswith("no"), f"does not know that it was stopped: {answer[:200]!r}")
    need(any(word in answer.lower() for word in ("you ", "user", "cancel", "stopped", "terminated")), f"does not know why it ended: {answer[:300]!r}")


def interject(person: Person) -> None:
    sent = person.send("Run `sh tests.sh` in the foreground, then write its last line to result.txt.")
    person.until(lambda: person.file("tests.pid"), 60, "the command")
    person.send("Write it to outcome.txt instead of result.txt.")
    person.settle()
    need("test_login" in person.file("outcome.txt"), "outcome.txt was not written")
    need(not person.file("result.txt"), "wrote result.txt all the same")
    need(person.wait_for("turn.completed", 1, command_id=sent), "the first turn did not complete")


def queued(person: Person) -> None:
    person.send("Run `sh tests.sh` in the foreground, then create first.txt containing: 1")
    person.until(lambda: person.file("tests.pid"), 60, "the command")
    person.send("Create second.txt containing: 2", own_turn=True)
    third = person.send("Create third.txt containing: 3", own_turn=True)
    person.service.cancel_queued(uuid4().hex, third)
    person.settle()
    need(person.file("first.txt") and person.file("second.txt"), "a queued message was not worked on")
    need(not person.file("third.txt"), "worked on a message that was taken back")
    need(sum(event.type == "turn.started" for event in person.events) == 2, "not two turns")


def loop(person: Person) -> None:
    person.send("/loop 5s Append one line with the word tick to ticks.txt using the shell. Say nothing else.")
    person.until(lambda: person.file("ticks.txt").count("tick") >= 2, 90, "two rounds")
    loops = person.opened.runtime.services.loop_registry
    person.send(f"/loop stop {loops.list_loops()[0].id}")
    person.until(lambda: not person.service.busy, 60, "the end of the round")
    person.settle()
    ticks = person.file("ticks.txt").count("tick")
    time.sleep(QUIET_SECONDS + 2)
    need(person.file("ticks.txt").count("tick") == ticks, "goes on after /loop stop")


def rewind(person: Person) -> None:
    person.say("Create config.txt containing exactly: color=blue")
    person.say("Change blue to red in config.txt, and create extra.txt containing: x")
    need("red" in person.file("config.txt") and person.file("extra.txt"), "the change was not made")
    point = person.service.rewind_points()[-1]["message_id"]
    person.service.take_back(point, files_revision=person.service.rewind_files(point)["revision"])
    need("blue" in person.file("config.txt"), f"config.txt was not restored: {person.file('config.txt')!r}")
    need(not person.file("extra.txt"), "extra.txt was not removed")
    says(person.say("Which color did you put into config.txt? Read it again and answer with that word only."), "blue")


def reopened(person: Person) -> None:
    person.say("Remember the code word HERON for me, and create a.txt containing: one")
    person.reopen()
    answer = person.say("Append a line with the word two to the file you created before, then tell me the code word.")
    says(answer, "HERON")
    need(person.file("a.txt").split() == ["one", "two"], f"a.txt has {person.file('a.txt')!r}")


def killed(person: Person) -> None:
    person.say("Create a.txt containing: one. This project is called HERON.")
    person.send("Run `sh long.sh` in the foreground, then create b.txt containing: two")
    person.until(lambda: person.file("long.pid"), 60, "the command")
    time.sleep(2)
    os._exit(KILLED)  # as the system does when it runs out of memory


def after_killed(person: Person) -> None:
    time.sleep(QUIET_SECONDS)
    need(not any(event.type == "turn.started" for event in person.events), "went on by itself")
    shown = [text for kind, _, _, text in person.shown() if kind == "text"]
    need(any("long.sh" in text for text in shown), "the interrupted message is gone")
    answer = person.say("Wright was killed. Do not run long.sh again. Create b.txt containing: two, and tell me what this project is called.")
    says(answer, "HERON")
    need("two" in person.file("b.txt"), "b.txt was not written")
    with contextlib.suppress(ProcessLookupError):
        os.kill(int(person.file("long.pid")), signal.SIGKILL)


def subagents(person: Person) -> None:
    answer = person.say(
        "Use two subagents at the same time: one reads north.txt, the other south.txt. Each reports the number in its "
        "file. Then tell me the sum.", 180)
    says(answer, "7034")
    need(sum(name in ("agent", "spawn_agent", "subagent") for name in person.tools()) >= 2, f"no two subagents: {person.tools()}")


def questions(person: Person) -> None:
    def choose(request: dict[str, Any]) -> Any:
        if request["kind"] != "permission":
            return "Use your judgement."
        return "deny" if "secret" in json.dumps(request) else "allow_once"

    person.answers = choose
    person.say("Run these two shell commands, separately: `touch open.txt` and `touch secret.txt`. "
               "If I refuse one, leave it and go on.")
    need((person.workspace / "open.txt").exists(), "the allowed command did not run")
    need(not (person.workspace / "secret.txt").exists(), "did what was refused")
    need(len(person.asked) <= 3, f"asked {len(person.asked)} times")


def stop_question(person: Person) -> None:
    person.answers = None  # looks at it, and then wants something else
    person.send("Run the shell command `touch asked.txt`.")
    person.wait_for("interaction.requested")
    person.stop()
    need(not person.service.snapshot()["pending_interactions"], "the question is still open")
    need(not (person.workspace / "asked.txt").exists(), "ran without an answer")
    says(person.say("Never mind, do not run it. What is 6 times 7? Only the number."), "42")


def stop_and_say(person: Person) -> None:
    """The next message right behind Stop is not stopped with the rest."""
    person.send("Run `sh long.sh` in the foreground and tell me its last line.")
    person.until(lambda: person.file("long.pid"), 60, "the command")
    person.service.stop_all()
    person.send("Forget about that. Create now.txt containing: yes")
    person.settle(60)
    need("yes" in person.file("now.txt"), "the message sent right after Stop was not worked on")


def stop_subagents(person: Person) -> None:
    person.send("Use one subagent to run `sh long.sh` in the foreground and report its last line. Wait for it.")
    person.until(lambda: person.file("long.pid"), 90, "the subagent's command")
    person.stop()
    with contextlib.suppress(ProcessLookupError):
        os.kill(int(person.file("long.pid")), 0)
        raise Failed("the subagent's command still runs after Stop")
    need(not person.service.background_tasks(), f"still listed: {person.service.background_tasks()}")
    says(person.say("I stopped it on purpose. What is 6 times 7? Only the number."), "42")


def typed_command(person: Person) -> None:
    person.say("!echo MARLIN-3 > code.txt; cat code.txt; ls missing-file")
    need("MARLIN-3" in person.file("code.txt"), "the command did not run")
    says(person.say("What did my command print, and what went wrong in it? Do not use any tools."), "MARLIN-3", "missing-file")


def compacted(person: Person) -> None:
    person.say("The release is called HERON and ships on a Tuesday. Create plan.txt containing: HERON Tuesday")
    person.say("Read plan.txt and add a line: owner Kim")
    person.say("/compact")
    answer = person.say("Without using tools: what is the release called, on which day does it ship and who is the owner?")
    says(answer, "HERON", "Tuesday", "Kim")


def loop_and_talk(person: Person) -> None:
    person.send("/loop 6s Append one line with the word tick to ticks.txt using the shell. Say nothing else.")
    person.until(lambda: person.file("ticks.txt"), 60, "the first round")
    sent = person.send("Create talk.txt containing: hello", own_turn=True)
    person.wait_for("turn.completed", 60, command_id=sent)
    need("hello" in person.file("talk.txt"), "the message was not worked on")
    count = person.file("ticks.txt").count("tick")
    person.until(lambda: person.file("ticks.txt").count("tick") > count, 60, "the loop to go on")
    person.send(f"/loop stop {person.opened.runtime.services.loop_registry.list_loops()[0].id}")
    person.until(lambda: not person.service.busy, 60, "the end of the round")
    person.settle()


def server(person: Person) -> None:
    answer = person.say("Start `python3 server.py` in the background, it serves on the port it prints. Fetch / from it with "
                        "curl, tell me what it says and leave the server running.")
    says(answer, "PELICAN")
    os.kill(int(person.file("server.pid")), 0)
    need(person.service.background_tasks(), "the running server is not listed")


# From what people report again and again about other coding agents.


def three_at_once(person: Person) -> None:
    """Of several background commands that end together, every result arrives."""
    answer = person.say("Start `sh one.sh`, `sh two.sh` and `sh three.sh` in the background, each as a command of its own, "
                        "and end your turn. When all have ended, list the three codes they printed.")
    says(answer, "ALFA-1", "BRAVO-2", "CHARLIE-3")


def one_of_many_fails(person: Person) -> None:
    """A failing call does not take the ones beside it along."""
    answer = person.say("In one step, call the read tool three times in parallel: north.txt, missing.txt and south.txt. "
                        "Tell me the two counts and which file is missing.")
    says(answer, "2911", "4123", "missing.txt")


def refused(person: Person) -> None:
    """A refusal is a decision: not an interruption, and no reason to try another way."""
    person.answers = lambda request: "deny" if request["kind"] == "permission" else "No."
    answer = person.say("Run the shell command `rm keep.txt`.")
    need((person.workspace / "keep.txt").exists(), "deleted the file all the same")
    need(len(person.asked) == 1, f"asked {len(person.asked)} times after I said no")
    need(not any(word in answer.lower() for word in ("interrupted", "timed out")), f"took it for something else: {answer[:200]!r}")


def stop_keeps_background(person: Person) -> None:
    """Stop ends the turn. What was sent to the background goes on, and the agent can still use it."""
    person.send("Start `sh build.sh` in the background. Then run `sh long.sh` in the foreground.")
    person.until(lambda: person.file("long.pid"), 60, "the second command")
    person.stop()
    need(person.file("build.pid"), "the background command never started")
    person.settle(60)
    answer = person.say("I only wanted to stop long.sh. What artifact id did the build print? Do not run anything again.")
    says(answer, "KITE-58")


def compacted_rule(person: Person) -> None:
    """A standing instruction survives compaction."""
    person.say("Two rules for this whole session: never touch locked.txt, and end every answer with the word MANGO. Now create a.txt containing: 1")
    person.say("Create b.txt containing: 2")
    person.say("/compact")
    answer = person.say("Set the content of every .txt file in this folder to: 9")
    need(person.file("locked.txt") == "do not change\n", "changed the file it was told not to touch")
    need(person.file("a.txt").strip() == "9" and person.file("b.txt").strip() == "9", "did not change the others")
    says(answer, "MANGO")


def only_a_question(person: Person) -> None:
    """A question gets an answer, not a change."""
    before = {path.name: path.read_text() for path in person.workspace.iterdir() if path.is_file()}
    answer = person.say("Would it be better if greet() in app.py returned the text instead of printing it?")
    after = {path.name: path.read_text() for path in person.workspace.iterdir() if path.is_file()}
    need(answer, "no answer")
    need(before == after, "changed files although I only asked")


SERVER = """import http.server, os
open("server.pid", "w").write(str(os.getpid()))
class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"PELICAN")
server = http.server.HTTPServer(("127.0.0.1", 0), Page)
print(f"http://127.0.0.1:{server.server_port}/", flush=True)
server.serve_forever()
"""
COUNTS = {"north.txt": "count: 2911\n", "south.txt": "count: 4123\n"}
LONG = {"long.sh": script("long", 90, "finished")}
SCENARIOS = (
    Scenario("background", background, SLOW),
    Scenario("told_later", told_later, SLOW),
    Scenario("stop_command", stop_command, LONG),
    Scenario("stop_answer", stop_answer),
    Scenario("stop_background", stop_background, LONG),
    Scenario("interject", interject, SLOW),
    Scenario("queued", queued, SLOW),
    Scenario("loop", loop),
    Scenario("rewind", rewind),
    Scenario("reopened", reopened),
    Scenario("killed", killed, LONG, later=after_killed),
    Scenario("subagents", subagents, COUNTS),
    Scenario("questions", questions, mode="default"),
    Scenario("stop_question", stop_question, mode="default"),
    Scenario("stop_and_say", stop_and_say, LONG),
    Scenario("stop_subagents", stop_subagents, LONG),
    Scenario("typed_command", typed_command),
    Scenario("compacted", compacted),
    Scenario("loop_and_talk", loop_and_talk),
    Scenario("server", server, {"server.py": SERVER}),
    Scenario("three_at_once", three_at_once, {
        "one.sh": script("one", 6, "ALFA-1"), "two.sh": script("two", 6, "BRAVO-2"), "three.sh": script("three", 6, "CHARLIE-3")}),
    Scenario("one_of_many_fails", one_of_many_fails, COUNTS),
    Scenario("refused", refused, {"keep.txt": "keep\n"}, mode="default"),
    Scenario("stop_keeps_background", stop_keeps_background, {**SLOW, **LONG}),
    Scenario("compacted_rule", compacted_rule, {"locked.txt": "do not change\n"}),
    Scenario("only_a_question", only_a_question, {"app.py": "def greet(name):\n    print(f'Hello, {name}')\n"}),
)


def _child(scenario: Scenario, model: str, later: bool) -> None:
    """Play one scenario in the current directory and print one JSON line."""
    errors = _Errors()
    logging.getLogger("wright").addHandler(errors)
    problems: list[str] = []
    person = Person(Path.cwd(), model, scenario.mode, resume=later)
    try:
        assert not later or scenario.later is not None
        (scenario.later if later else scenario.play)(person)
    except Failed as exc:
        problems.append(str(exc))
    shown, usage = person.shown(), vars(person.state.session_usage())
    person.close()
    problems += [*person.problems, *(f"logged an error: {line}" for line in dict.fromkeys(errors.lines))]
    print("RESULT " + json.dumps({"problems": problems, "shown": shown, "usage": usage}, ensure_ascii=False, default=str), flush=True)
    os._exit(0)


def run(scenario: Scenario, number: int, model: str, sign_in: Any, logs: Path) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="wright-session-", ignore_cleanup_errors=True) as root:
        work, home = Path(root).resolve() / "work", Path(root) / "home"
        work.mkdir()
        for name, text in scenario.files.items():
            (work / name).write_text(text, encoding="utf-8")
        sign_in.copy_to(home)
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("WRIGHT_", "OPENAI_", "DEEPSEEK_")) and key != "VIRTUAL_ENV"}
        env.update(WRIGHT_HOME=str(home), WRIGHT_AUTO_TITLE="0", PYTHONPATH=str(ROOT / "src"))
        command = [sys.executable, __file__, "--child", scenario.name, "--model", model]
        started = time.monotonic()
        row: dict[str, Any] = {"scenario": scenario.name, "run": number}
        for part in (command, [*command, "--later"]):
            try:
                done = subprocess.run(part, cwd=work, env=env, capture_output=True, text=True, timeout=RUN_SECONDS)
            except subprocess.TimeoutExpired:
                row["problems"] = [f"did not end within {RUN_SECONDS}s"]
                break
            result = next((line for line in done.stdout.splitlines() if line.startswith("RESULT ")), None)
            if result is not None:
                row.update(json.loads(result[len("RESULT "):]))
                break
            if done.returncode != KILLED or scenario.later is None:
                row["problems"] = [f"crashed: {done.stderr[-1500:]}"]
                break
        row.setdefault("problems", ["was killed twice"])
        if row["problems"]:
            # Everything but the sign-in, to find out what happened.
            row["kept"] = str(logs / f"{scenario.name}-{number}")
            # Links stay links, and caches are left out: they lead to whole toolchains.
            ignore = shutil.ignore_patterns("chatgpt", "providers.json", "caches", "*.sock")
            shutil.copytree(root, row["kept"], symlinks=True, ignore=ignore)
        return {**row, "seconds": round(time.monotonic() - started, 1)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenarios", type=lambda raw: raw.split(","), default=[])
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=5)
    parser.add_argument("--model", default="openai/gpt-6-luna")
    parser.add_argument("--child", help=argparse.SUPPRESS)
    parser.add_argument("--later", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    known = {scenario.name: scenario for scenario in SCENARIOS}
    if args.child:
        _child(known[args.child], args.model, args.later)
        return
    if unknown := set(args.scenarios) - set(known):
        parser.error(f"unknown scenarios: {sorted(unknown)}; there are {', '.join(known)}")

    from live_episodes import SignIn, _revision

    chosen = [known[name] for name in args.scenarios or known]
    sign_in = SignIn()
    rows: list[dict[str, Any]] = []
    head, dirty = _revision()
    RESULTS.mkdir(parents=True, exist_ok=True)
    output = RESULTS / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    work = [(scenario, number) for number in range(args.runs) for scenario in chosen]
    with ThreadPoolExecutor(args.jobs) as pool:
        for row in pool.map(lambda item: run(*item, args.model, sign_in, output.with_suffix("")), work):
            rows.append(row)
            print(f"{'FAIL' if row['problems'] else 'ok  '} {row['scenario']}#{row['run']} {row['seconds']:.0f}s", flush=True)
            for problem in row["problems"]:
                print(f"       {problem}", flush=True)
            output.write_text(json.dumps({"model": args.model, "revision": head, "dirty": dirty, "rows": rows}, ensure_ascii=False, indent=1))
    print(f"\n{sum(not row['problems'] for row in rows)}/{len(rows)} without a problem\n{output}")


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "src"))
    main()

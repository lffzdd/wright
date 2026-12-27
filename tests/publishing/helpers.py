"""A repository, a remote reached through a fake ssh, and a fake gh. Nothing leaves this machine."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from wright.application.composition.capabilities import assemble_tool_capabilities
from wright.application.permission.service import PermissionService
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.application.session_runtime.interaction import DeniedPrompter
from wright.application.tool_execution.approval import InteractiveApprovalHandler
from wright.application.tool_execution.dispatch import ToolDispatchService
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall
from wright.infrastructure.config.permission_store import FilePermissionRepository
from wright.infrastructure.publishing import GitPublisher
from wright.infrastructure.tools.publish_tools import publish_tools

SSH = """#!/bin/sh
echo "$@" >> "$FAKE_LOG/ssh"
for last; do :; done
protocol=$GIT_PROTOCOL
for name in $(env | sed -n 's/^\\(GIT_[A-Z0-9_]*\\)=.*/\\1/p'); do unset "$name"; done
[ -n "$protocol" ] && export GIT_PROTOCOL="$protocol"
cd "$FAKE_REMOTES" && eval "$last"
"""

GH = """#!{python}
import json, os, sys
log = os.environ["FAKE_LOG"]
body = sys.stdin.read()
with open(log + "/gh", "a") as out:
    out.write(json.dumps({{"argv": sys.argv[1:], "body": body, "cwd": os.getcwd(),
        "env": sorted(k for k in os.environ if k.startswith(("GH_", "GIT_", "GITHUB_")))}}) + "\\n")
with open(log + "/gh-answer") as source:
    answers = json.load(source)
method = sys.argv[sys.argv.index("--method") + 1]
path = sys.argv[sys.argv.index("--header") + 2]
answer = answers.get(method + " " + path) or answers[method]
if "text" in answer:
    sys.stdout.write(answer["text"])
    sys.exit(0)
print(json.dumps(answer["out"]))
print(answer.get("err", ""), file=sys.stderr)
sys.exit(answer.get("code", 0))
"""


class Lab:
    """``work`` is the untrusted checkout; everything else is the user's machine."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, template: Lab | None = None) -> None:
        self.root = tmp_path
        self.remotes, self.log, self.bin = tmp_path / "remotes", tmp_path / "log", tmp_path / "bin"
        self.work, self.home = tmp_path / "checkout", tmp_path / "home"
        for folder in (self.log, self.bin, self.home):
            folder.mkdir()
        self.canary = self.log / "canary"
        self.script("ssh-for-tests", SSH)
        self.script("gh", GH.format(python=sys.executable))
        self.config = self.home / ".gitconfig"
        self.config.write_text(
            f'[user]\n\tname = Test\n\temail = test@example.test\n[core]\n\tsshCommand = {self.bin}/ssh-for-tests\n'
            "[ssh]\n\tvariant = ssh\n[init]\n\tdefaultBranch = main\n[protocol \"file\"]\n\tallow = always\n"
        )
        for name in [name for name in os.environ if name.startswith(("GIT_", "GH_", "GITHUB_"))]:
            monkeypatch.delenv(name)
        monkeypatch.setenv("HOME", str(self.home))
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        monkeypatch.setenv("FAKE_LOG", str(self.log))
        monkeypatch.setenv("FAKE_REMOTES", str(self.remotes))
        monkeypatch.setenv("PATH", f"{self.bin}{os.pathsep}{os.environ['PATH']}")
        self.publisher = GitPublisher()
        if template is not None:
            shutil.copytree(template.remotes, self.remotes)
            shutil.copytree(template.work, self.work)
            return
        self.remotes.mkdir()
        self.remote("app")
        self.git("clone", "-q", "git@example.test:app.git", str(self.work), cwd=tmp_path)
        self.commit("first")
        self.git("push", "-q", "origin", "main")
        self.git("switch", "-qc", "feature")
        self.commit("add the feature")
        self.forget()

    def script(self, name: str, text: str) -> Path:
        path = self.bin / name
        path.write_text(text)
        path.chmod(0o755)
        return path

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return subprocess.run(["git", *args], cwd=cwd or self.work, check=True, capture_output=True, text=True).stdout.strip()

    def remote(self, name: str) -> Path:
        path = self.remotes / f"{name}.git"
        self.git("init", "-q", "--bare", str(path), cwd=self.root)
        return path

    def commit(self, subject: str, *, cwd: Path | None = None) -> str:
        target = (cwd or self.work) / f"{abs(hash(subject))}.txt"
        target.write_text(subject)
        self.git("add", ".", cwd=cwd)
        self.git("commit", "-qm", subject, cwd=cwd)
        return self.git("rev-parse", "HEAD", cwd=cwd)

    def heads(self, name: str = "app") -> dict[str, str]:
        lines = self.git("for-each-ref", "--format=%(refname) %(objectname)", cwd=self.remotes / f"{name}.git").splitlines()
        return dict(line.split(" ") for line in lines)

    def forget(self) -> None:
        for name in ("ssh", "gh", "canary"):
            (self.log / name).unlink(missing_ok=True)

    @property
    def contacted(self) -> bool:
        return (self.log / "ssh").exists() or (self.log / "gh").exists()

    def gh_answers(self, post: dict, get: dict | None = None, **paths: dict) -> None:
        """``paths`` answers one call, such as ``**{"POST graphql": ...}``, before the method does."""
        (self.log / "gh-answer").write_text(json.dumps({"POST": post, "GET": get or {"out": []}, **paths}))

    def gh_calls(self) -> list[dict]:
        path = self.log / "gh"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def session(self, answer=None, *, mode: str | None = None) -> Caller:
        return Caller(self, answer, mode)


class Caller:
    """Runs the tools through the real dispatcher and permission service."""

    def __init__(self, lab: Lab, answer, mode) -> None:
        self.lab, self.answer, self.prompts = lab, answer, []
        self.state = Session.create("publish", lab.work)
        self.service = PermissionService(FilePermissionRepository(lab.work))
        self.service.publisher = lab.publisher
        if mode:
            self.service.set_modes(self.state, permission_mode=mode)
        self.tools = {tool.name: tool for tool in publish_tools}

    def prompt_permission(self, prompt):
        self.prompts.append(prompt)
        return self.answer(prompt) if callable(self.answer) else self.answer

    def call(self, name: str, **arguments):
        prompter = DeniedPrompter() if self.answer is None else self
        dispatch = ToolDispatchService(
            self.tools, assemble_tool_capabilities(self.state, None, None, permissions=self.service), session=self.state,
            permission_workflow=AuthorizationWorkflow(approval_handler=InteractiveApprovalHandler(prompter)),
        )
        return dispatch.execute([ToolCall(name, arguments, "call-1")])[0].result

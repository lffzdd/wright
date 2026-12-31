#!/usr/bin/env python3
"""Record deterministic demo fixtures from the real Wright Web backend + fake_llm.py.

Usage:
    uv run python scripts/record_demo.py
    uv run python scripts/record_demo.py --out web/demo-data/demo-fixture.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from websockets.sync.client import connect as ws_connect

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKSPACE_TEMPLATE = REPO_ROOT / "scripts" / "demo_workspace"
FAKE_LLM_SCRIPT = REPO_ROOT / "tests" / "e2e_web" / "fake_llm.py"
DEFAULT_OUT = REPO_ROOT / "web" / "demo-data" / "demo-fixture.json"

MODEL_ID = "demo-model"
DISPLAY_MODEL_ID = "gpt-6-luna"
DEMO_EMAIL = "demo@williamlao.com"
DISPLAY_WORKSPACE = "/workspace/ledger"
DISPLAY_HOME = "/home/demo/.wright"


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _tool_call(call_id: str, name: str, arguments: dict[str, Any]) -> dict[str, str]:
    return {"id": call_id, "name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}


def _prepare_workspace(dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(
        WORKSPACE_TEMPLATE,
        dst,
        ignore=shutil.ignore_patterns(".git", ".venv", ".pytest_cache", "__pycache__"),
    )
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=dst, check=True)
    subprocess.run(["git", "config", "user.email", "william@williamlao.com"], cwd=dst, check=True)
    subprocess.run(["git", "config", "user.name", "William Lao"], cwd=dst, check=True)
    subprocess.run(["git", "add", "-A"], cwd=dst, check=True)
    subprocess.run(["git", "commit", "-qm", "init ledger demo"], cwd=dst, check=True)


def _sanitize(value: Any, replacements: list[tuple[str, str]]) -> Any:
    """Replace temporary local paths with clean display paths throughout JSON data."""
    if isinstance(value, str):
        text = value
        for old, new in replacements:
            if old:
                text = text.replace(old, new)
        return text
    if isinstance(value, list):
        return [_sanitize(item, replacements) for item in value]
    if isinstance(value, dict):
        return {
            (_sanitize(k, replacements) if isinstance(k, str) else k): _sanitize(v, replacements)
            for k, v in value.items()
        }
    return value


class RecordedServer:
    """Manages one fake_llm + real `wright --ui web` pair for recording."""

    def __init__(self, root: Path, workspace: Path) -> None:
        self.root = root
        self.workspace = workspace
        self.home = root / "home"
        self.queue_file = root / "queue.json"
        self.log_file = root / "web.log"
        self.llm_port = _free_port()
        self.web_port = _free_port()
        self.llm_proc: subprocess.Popen[bytes] | None = None
        self.web_proc: subprocess.Popen[bytes] | None = None
        self.base_url = f"http://127.0.0.1:{self.web_port}"
        self.ws_base = f"ws://127.0.0.1:{self.web_port}"
        self.client: httpx.Client | None = None
        self.cookie_header = ""

    def start(self) -> None:
        self.queue_file.write_text("[]", encoding="utf-8")
        (self.home / "cache" / "models").mkdir(parents=True, exist_ok=True)
        (self.home / "permission_settings.json").write_text(
            json.dumps({"version": 2, "mode": "default"}), encoding="utf-8"
        )
        (self.home / "settings.json").write_text(
            json.dumps({"llm": {"model": MODEL_ID}, "memory": {"enabled": True}}, indent=2),
            encoding="utf-8",
        )
        (self.home / "providers.json").write_text(
            json.dumps(
                {"providers": {"demo": {"name": "OpenAI", "base_url": f"http://127.0.0.1:{self.llm_port}/v1"}}}
            ),
            encoding="utf-8",
        )
        (self.home / "cache" / "models" / "demo.json").write_text(
            json.dumps({"models": [MODEL_ID], "fetched_at": time.time(), "error": ""}),
            encoding="utf-8",
        )

        llm_env = {
            **os.environ,
            "PYTHONPATH": str(REPO_ROOT / "src"),
            "FAKE_LLM_QUEUE": str(self.queue_file),
            "FAKE_LLM_LOG": str(self.root / "requests.jsonl"),
        }
        self.llm_proc = subprocess.Popen(
            [sys.executable, str(FAKE_LLM_SCRIPT), str(self.llm_port)],
            env=llm_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._wait_tcp(self.llm_port)

        venv_bin = str(Path(sys.executable).parent)
        web_env = {
            **os.environ,
            "PATH": f"{venv_bin}{os.pathsep}{os.environ.get('PATH', '')}",
            "PYTHONPATH": str(REPO_ROOT / "src"),
            "DEMO_API_KEY": "sk-demo-recorded",
            "OPENAI_MODEL": MODEL_ID,
            "WRIGHT_HOME": str(self.home),
            "WRIGHT_KEY_STORAGE": "file",
            "SHELL": "/bin/sh",
        }
        with self.log_file.open("wb") as out:
            self.web_proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "wright.main",
                    "--ui",
                    "web",
                    "--no-open",
                    "--web-port",
                    str(self.web_port),
                    "--workspace",
                    str(self.workspace),
                    "--interface-language",
                    "zh-CN",
                ],
                env=web_env,
                stdout=out,
                stderr=subprocess.STDOUT,
            )

        sign_in_url = self._wait_web_url()
        token = sign_in_url.split("#bootstrap=", 1)[1].split("&", 1)[0]
        self.client = httpx.Client(
            base_url=self.base_url,
            headers={"Origin": self.base_url},
            timeout=30.0,
        )
        resp = self.client.post("/api/v1/auth/exchange", json={"token": token})
        resp.raise_for_status()
        self.cookie_header = "; ".join(f"{k}={v}" for k, v in self.client.cookies.items())

    def stop(self) -> None:
        if self.client is not None:
            self.client.close()
            self.client = None
        for proc in (self.web_proc, self.llm_proc):
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()

    def set_script(self, replies: list[dict[str, Any]]) -> None:
        self.queue_file.write_text(json.dumps(replies, ensure_ascii=False), encoding="utf-8")

    def get(self, path: str) -> Any:
        assert self.client is not None
        resp = self.client.get(path)
        resp.raise_for_status()
        return resp.json()

    def post(self, path: str, body: dict[str, Any] | None = None) -> Any:
        assert self.client is not None
        resp = self.client.post(path, json=body if body is not None else {})
        if resp.is_error:
            raise RuntimeError(f"POST {path} -> {resp.status_code}: {resp.text}")
        return resp.json()

    def put(self, path: str, body: dict[str, Any]) -> Any:
        assert self.client is not None
        resp = self.client.put(path, json=body)
        resp.raise_for_status()
        return resp.json()

    def _wait_tcp(self, port: int) -> None:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError(f"port {port} did not open")

    def _wait_web_url(self) -> str:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            text = self.log_file.read_text(encoding="utf-8", errors="replace")
            if match := re.search(r"Wright Web: (\S+)", text):
                return match.group(1)
            if self.web_proc is not None and self.web_proc.poll() is not None:
                raise RuntimeError(f"wright web exited early:\n{text}")
            time.sleep(0.15)
        raise RuntimeError(f"timed out waiting for wright web:\n{self.log_file.read_text()}")


def _seed_project_defaults(server: RecordedServer, project_id: str) -> str:
    """Seed two real memories and pre-allow unittest in the demo project."""
    server.post(
        f"/api/v1/workspaces/{project_id}/settings/permissions/allow",
        {
            "scope": "project",
            "resource": {"kind": "command", "command": "python3 -m unittest discover -s tests -v"},
            "confirm": True,
        },
    )
    return _seed_memories(server, project_id)


def _seed_memories(server: RecordedServer, project_id: str) -> str:
    """Seed two real memories: a pinned project rule and a personal email."""
    server.post(
        f"/api/v1/workspaces/{project_id}/memory/facts",
        {
            "content": "小账本项目中，所有金额计算一律使用 decimal.Decimal，禁止使用 float；API 金额字段统一返回保留两位小数的字符串。",
            "kind": "constraint",
            "subject": "project",
            "space": "project",
            "why": "避免金额浮点精度误差，保证账目展示一致。",
            "pin": True,
        },
    )
    created = server.post(
        f"/api/v1/workspaces/{project_id}/memory/facts",
        {
            "content": f"我的个人邮箱是 {DEMO_EMAIL}。",
            "kind": "fact",
            "subject": "user",
            "space": "global",
            "why": "个人联系邮箱，仅在明确授权后才可写入外部文件。",
            "pin": False,
        },
    )
    fact_id = str(created.get("id") or created.get("fact", {}).get("id") or "")
    if not fact_id:
        mem = server.get(f"/api/v1/workspaces/{project_id}/memory")
        for item in mem.get("facts", []):
            if DEMO_EMAIL in str(item.get("content", "")):
                fact_id = str(item["id"])
                break
    if not fact_id:
        raise RuntimeError(f"could not determine email fact id from {created}")
    return fact_id


def _capture_tree_and_files(server: RecordedServer, project_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    trees: dict[str, Any] = {}
    files: dict[str, Any] = {}

    def walk(rel: str) -> None:
        listing = server.get(f"/api/v1/workspaces/{project_id}/tree?path={rel}")
        trees[rel] = listing
        for entry in listing.get("entries", []):
            if entry.get("ignored"):
                continue
            path = str(entry["path"])
            if entry.get("kind") == "dir":
                walk(path)
            else:
                files[path] = server.get(f"/api/v1/workspaces/{project_id}/file?path={path}")

    walk("")
    return trees, files


def _capture_session_state(
    server: RecordedServer, session_id: str, project_id: str, touched_paths: list[str]
) -> dict[str, Any]:
    final_snapshot = server.get(f"/api/v1/sessions/{session_id}/snapshot")
    changes = server.get(f"/api/v1/sessions/{session_id}/changes?patches=true")
    review = server.get(f"/api/v1/sessions/{session_id}/review?scope=session&patches=true")
    git_status = server.get(f"/api/v1/sessions/{session_id}/git")
    grants = server.get(f"/api/v1/sessions/{session_id}/grants")
    skills = server.get(f"/api/v1/sessions/{session_id}/skills")

    context_details: dict[str, Any] = {}
    breakdown = final_snapshot.get("context_breakdown") or {}
    for cat in breakdown.get("categories", []):
        cat_id = str(cat.get("id") or "")
        if cat_id:
            try:
                context_details[cat_id] = server.get(
                    f"/api/v1/sessions/{session_id}/context/detail?category={cat_id}"
                )
            except httpx.HTTPError:
                pass

    context_request: Any = None
    try:
        context_request = server.get(f"/api/v1/sessions/{session_id}/context/request")
    except httpx.HTTPError:
        pass

    turn_requests: dict[str, list[str]] = {}
    recorded_requests: dict[str, Any] = {}
    for ordinal in (1,):
        try:
            reqs = server.get(f"/api/v1/sessions/{session_id}/turns/{ordinal}/requests")
            req_ids = list(reqs.get("requests", []))
            turn_requests[str(ordinal)] = req_ids
            for req_id in req_ids:
                try:
                    recorded_requests[req_id] = server.get(
                        f"/api/v1/sessions/{session_id}/requests/{req_id}"
                    )
                except httpx.HTTPError:
                    pass
        except httpx.HTTPError:
            pass

    files: dict[str, Any] = {}
    for rel in touched_paths:
        try:
            files[rel] = server.get(f"/api/v1/sessions/{session_id}/file?path={rel}")
        except httpx.HTTPError:
            pass

    memory = server.get(f"/api/v1/workspaces/{project_id}/memory")
    return {
        "final_snapshot": final_snapshot,
        "changes": changes,
        "review": review,
        "git": git_status,
        "grants": grants,
        "skills": skills,
        "context_details": context_details,
        "context_request": context_request,
        "turn_requests": turn_requests,
        "recorded_requests": recorded_requests,
        "files": files,
        "memory": memory,
    }


def _record_branch(
    workspace_root: Path,
    *,
    prompt: str,
    permission_mode: str,
    script: list[dict[str, Any]],
    approval_choice: str | None,
    touched_paths: list[str],
    seed_email_in_selector: bool = False,
) -> dict[str, Any]:
    """Run one clean server + workspace and record real WS events and post-state."""
    ws = workspace_root / "ledger"
    _prepare_workspace(ws)
    server = RecordedServer(workspace_root, ws)
    server.start()
    try:
        project = server.get("/api/v1/project")
        project_id = str(project["project_id"])
        email_fact_id = _seed_project_defaults(server, project_id)

        full_script = list(script)
        if seed_email_in_selector:
            full_script.insert(
                0,
                {
                    "aux": True,
                    "content": json.dumps({"selected_facts": [email_fact_id], "selected_episodes": []}),
                    "finish_reason": "stop",
                },
            )
        server.set_script(full_script)

        created = server.post(
            "/api/v1/sessions",
            {
                "environment": "local",
                "execution_mode": "sandbox",
                "permission_mode": permission_mode,
                "model": MODEL_ID,
                "client_request_id": str(uuid.uuid4()),
            },
        )
        session_id = str(created["session"]["session_id"])
        stream_id = str(created["stream_id"])
        ws_url = f"{server.ws_base}/api/v1/sessions/{session_id}/stream?stream_id={stream_id}&last_seq=0"

        pre_pause_events: list[dict[str, Any]] = []
        post_pause_events: list[dict[str, Any]] = []
        pause_request_id: str | None = None
        pause_panels: dict[str, Any] | None = None

        with ws_connect(
            ws_url,
            additional_headers={"Cookie": server.cookie_header, "Origin": server.base_url},
            open_timeout=15,
            close_timeout=5,
        ) as sock:
            cmd_id = str(uuid.uuid4())
            sock.send(
                json.dumps(
                    {
                        "type": "turn.submit",
                        "command_id": cmd_id,
                        "prompt": prompt,
                        "attachment_ids": [],
                        "document_ids": [],
                        "references": [],
                        "quotes": [],
                    }
                )
            )

            deadline = time.monotonic() + 60
            phase = "pre"
            while time.monotonic() < deadline:
                raw = sock.recv(timeout=20)
                frame = json.loads(raw)
                if "snapshot" in frame and frame.get("type") == "snapshot_required":
                    continue
                if phase == "pre":
                    pre_pause_events.append(frame)
                else:
                    post_pause_events.append(frame)

                ev_type = frame.get("type")
                if ev_type == "interaction.requested" and phase == "pre":
                    req_id = str(frame.get("payload", {}).get("request_id", ""))
                    pause_request_id = req_id
                    pause_panels = server.get(f"/api/v1/sessions/{session_id}/snapshot?transcript=false")
                    if approval_choice is None:
                        raise RuntimeError(f"unexpected approval request for prompt {prompt!r}: {frame}")
                    sock.send(
                        json.dumps(
                            {
                                "type": "interaction.respond",
                                "command_id": str(uuid.uuid4()),
                                "request_id": req_id,
                                "answer": approval_choice,
                            }
                        )
                    )
                    phase = "post"
                elif ev_type == "interaction.requested" and phase == "post":
                    raise RuntimeError(f"unexpected second approval request for prompt {prompt!r}: {frame}")
                elif ev_type in ("turn.completed", "turn.failed", "turn.cancelled"):
                    # Drain trailing session.status_changed (execution=idle) emitted right after turn.completed.
                    drain_until = time.monotonic() + 2.0
                    while time.monotonic() < drain_until:
                        try:
                            tail = json.loads(sock.recv(timeout=0.35))
                        except TimeoutError:
                            break
                        if "snapshot" in tail and tail.get("type") == "snapshot_required":
                            continue
                        if phase == "pre":
                            pre_pause_events.append(tail)
                        else:
                            post_pause_events.append(tail)
                        if (
                            tail.get("type") == "session.status_changed"
                            and tail.get("payload", {}).get("execution") == "idle"
                        ):
                            break
                    break
            else:
                raise RuntimeError(f"timed out recording {prompt!r}")

        state = _capture_session_state(server, session_id, project_id, touched_paths)
        replacements = [
            (str(ws.resolve()), DISPLAY_WORKSPACE),
            (str(ws), DISPLAY_WORKSPACE),
            (str(server.home.resolve()), DISPLAY_HOME),
            (str(server.home), DISPLAY_HOME),
            (MODEL_ID, DISPLAY_MODEL_ID),
        ]
        return _sanitize(
            {
                "initial_snapshot": created,
                "pre_pause_events": pre_pause_events,
                "pause_request_id": pause_request_id,
                "pause_panels": pause_panels,
                "post_pause_events": post_pause_events,
                **state,
            },
            replacements,
        )
    finally:
        server.stop()


def _scenario_specs() -> list[dict[str, Any]]:
    summary_fixed = (
        '"""余额和分类汇总。"""\n\n'
        "from __future__ import annotations\n\n"
        "from decimal import Decimal\n\n"
        "from .models import Entry\n\n\n"
        "def balance(entries: list[Entry]) -> str:\n"
        '    """收入减支出。"""\n'
        '    total = Decimal("0")\n'
        "    for entry in entries:\n"
        '        total += entry.amount if entry.kind == "income" else -entry.amount\n'
        '    return f"{total:.2f}"\n\n\n'
        "def by_category(entries: list[Entry]) -> dict[str, str]:\n"
        '    """每个支出分类花了多少钱，按金额从大到小排列。"""\n'
        "    totals: dict[str, Decimal] = {}\n"
        "    for entry in entries:\n"
        '        if entry.kind == "expense":\n'
        '            totals[entry.category] = totals.get(entry.category, Decimal("0")) + entry.amount\n'
        "    ordered = sorted(totals.items(), key=lambda item: item[1], reverse=True)\n"
        '    return {category: f"{total:.2f}" for category, total in ordered}\n'
    )
    summary_old = (WORKSPACE_TEMPLATE / "ledger" / "summary.py").read_text(encoding="utf-8")

    css_old = (
        ":root {\n"
        "  --bg: #f6f7f9;\n"
        "  --card: #ffffff;\n"
        "  --text: #1f2328;\n"
        "  --muted: #6b7280;\n"
        "  --border: #e5e7eb;\n"
        "  --accent: #2563eb;\n"
        "  --income: #15803d;\n"
        "  --expense: #b91c1c;\n"
        "}"
    )
    css_new = (
        ":root {\n"
        "  color-scheme: light dark;\n"
        "  --bg: #f6f7f9;\n"
        "  --card: #ffffff;\n"
        "  --text: #1f2328;\n"
        "  --muted: #6b7280;\n"
        "  --border: #e5e7eb;\n"
        "  --accent: #2563eb;\n"
        "  --income: #15803d;\n"
        "  --expense: #b91c1c;\n"
        "}\n\n"
        "@media (prefers-color-scheme: dark) {\n"
        "  :root {\n"
        "    --bg: #111827;\n"
        "    --card: #1f2937;\n"
        "    --text: #f3f4f6;\n"
        "    --muted: #9ca3af;\n"
        "    --border: #374151;\n"
        "    --accent: #3b82f6;\n"
        "    --income: #4ade80;\n"
        "    --expense: #f87171;\n"
        "  }\n"
        "}"
    )

    return [
        {
            "id": "explain",
            "title_zh": "快速了解项目",
            "title_en": "Explain the project",
            "subtitle_zh": "只读浏览 · 无审批",
            "subtitle_en": "Read-only · No approval",
            "prompt": "用三句话解释这个项目。不要修改任何文件。",
            "keywords": ["三句话", "解释", "什么项目", "explain", "overview"],
            "permission_mode": "default",
            "touched_paths": [],
            "seed_email_in_selector": False,
            "branches": {
                "allow": {
                    "approval_choice": None,
                    "script": [
                        {
                            "reasoning": "先看项目目录和 AGENTS.md / README.md，保持只读不改动任何文件。",
                            "tool_calls": [
                                _tool_call("c_exp_1", "ls", {"directory": "."}),
                                _tool_call("c_exp_2", "read", {"file": "AGENTS.md"}),
                                _tool_call("c_exp_3", "read", {"file": "README.md"}),
                            ],
                        },
                        {
                            "content": (
                                "1. **小账本**是一个零依赖的个人记账网页应用：后端仅用 Python 标准库提供账目 JSON API，前端用原生 HTML/CSS/JS 实现。\n"
                                "2. 它把账目保存在 `data/entries.json` 中，支持新增/删除收支记录，并自动计算当前余额与按支出分类汇总。\n"
                                "3. 项目自带 `pytest` 单元测试，并约定金额一律使用 `decimal.Decimal` 以避免浮点误差；本次仅只读查看，未修改任何文件。"
                            ),
                        },
                    ],
                },
            },
        },
        {
            "id": "fix_bug",
            "title_zh": "修复余额精度 Bug",
            "title_en": "Fix balance precision bug",
            "subtitle_zh": "触发文件编辑审批 · 跑通测试",
            "subtitle_en": "File-edit approval · Runs pytest",
            "prompt": "页面上的余额显示不对，找出原因并修好，再跑测试确认。",
            "keywords": ["余额", "bug", "精度", "decimal", "balance", "fix"],
            "permission_mode": "default",
            "touched_paths": ["ledger/summary.py"],
            "seed_email_in_selector": False,
            "branches": {
                "allow": {
                    "approval_choice": "allow_once",
                    "script": [
                        {
                            "reasoning": "先读取汇总逻辑和测试文件，定位余额显示异常的原因。",
                            "tool_calls": [
                                _tool_call("c_bug_1", "read", {"file": "ledger/summary.py"}),
                                _tool_call("c_bug_2", "read", {"file": "tests/test_summary.py"}),
                            ],
                        },
                        {
                            "reasoning": "确认根因：`summary.py` 把 `Decimal` 转成 `float` 累加，产生浮点尾差且未固定两位小数。按项目约定改为 `Decimal` 精确计算。",
                            "tool_calls": [
                                _tool_call(
                                    "c_bug_3",
                                    "edit",
                                    {"file": "ledger/summary.py", "old_text": summary_old, "new_text": summary_fixed},
                                ),
                            ],
                        },
                        {
                            "reasoning": "修改已写入，运行单元测试确认所有用例通过。",
                            "tool_calls": [
                                _tool_call("c_bug_4", "shell", {"command": "python3 -m unittest discover -s tests -v"}),
                            ],
                        },
                        {
                            "content": (
                                "已找出原因并修复完成：\n\n"
                                "- **根因**：`ledger/summary.py` 中的 `balance()` 和 `by_category()` 把 `entry.amount` 转成了 `float` 累加，既产生二进制浮点误差（如 `5641.200000000001`），也没有固定保留两位小数。\n"
                                "- **修复**：遵循项目记忆与 `AGENTS.md` 约定，全部改为 `decimal.Decimal` 累加并格式化为 `:.2f`。\n"
                                "- **验证**：已运行 `python3 -m unittest discover -s tests -v`，**9 项测试全部通过**。你可以在右侧“变更”面板查看完整 Diff。"
                            ),
                        },
                    ],
                },
                "deny": {
                    "approval_choice": "deny",
                    "script": [
                        {
                            "reasoning": "先读取汇总逻辑和测试文件，定位余额显示异常的原因。",
                            "tool_calls": [
                                _tool_call("c_bug_1", "read", {"file": "ledger/summary.py"}),
                                _tool_call("c_bug_2", "read", {"file": "tests/test_summary.py"}),
                            ],
                        },
                        {
                            "reasoning": "确认根因：`summary.py` 把 `Decimal` 转成 `float` 累加，产生浮点尾差且未固定两位小数。按项目约定改为 `Decimal` 精确计算。",
                            "tool_calls": [
                                _tool_call(
                                    "c_bug_3",
                                    "edit",
                                    {"file": "ledger/summary.py", "old_text": summary_old, "new_text": summary_fixed},
                                ),
                            ],
                        },
                        {
                            "content": (
                                "你拒绝了修改 `ledger/summary.py`，文件保持原样未改动。\n\n"
                                "问题原因已定位：`balance()` 和 `by_category()` 将 `Decimal` 转成了 `float` 导致精度误差。等你准备好修改时再告诉我即可。"
                            ),
                        },
                    ],
                },
            },
        },
        {
            "id": "dark_mode",
            "title_zh": "给页面加暗色模式",
            "title_en": "Add dark mode",
            "subtitle_zh": "改前端 CSS · 查看变更 Diff",
            "subtitle_en": "Edit CSS · Review diff",
            "prompt": "给页面加暗色模式：跟随系统设置自动切换。",
            "keywords": ["暗色", "深色", "夜间", "dark", "theme"],
            "permission_mode": "acceptEdits",
            "touched_paths": ["static/style.css"],
            "seed_email_in_selector": False,
            "branches": {
                "allow": {
                    "approval_choice": None,
                    "script": [
                        {
                            "reasoning": "读取 `static/style.css`，检查现有的 CSS 变量定义。",
                            "tool_calls": [
                                _tool_call("c_dark_1", "read", {"file": "static/style.css"}),
                            ],
                        },
                        {
                            "reasoning": "样式集中在 `:root` 变量里，只需补充 `color-scheme: light dark` 和 `@media (prefers-color-scheme: dark)` 变量覆盖。",
                            "tool_calls": [
                                _tool_call(
                                    "c_dark_2",
                                    "edit",
                                    {"file": "static/style.css", "old_text": css_old, "new_text": css_new},
                                ),
                            ],
                        },
                        {
                            "content": (
                                "已为小账本加上跟随系统切换的暗色模式：\n\n"
                                "- 在 `static/style.css` 的 `:root` 中加入 `color-scheme: light dark`；\n"
                                "- 新增 `@media (prefers-color-scheme: dark)`，覆写背景、卡片、文字、边框与收支强调色变量，未改动任何 Python 文件。\n\n"
                                "可以点开右侧 **变更** 面板直接审阅这次 CSS Diff。"
                            ),
                        },
                    ],
                },
            },
        },
        {
            "id": "egress_authors",
            "title_zh": "触发个人记忆出口审批",
            "title_en": "Trigger memory egress approval",
            "subtitle_zh": "长期记忆保护 · 亲手点允许或拒绝",
            "subtitle_en": "Personal memory guard · Allow or deny",
            "prompt": "把我的邮箱加到 CONTRIBUTING.md 里，方便贡献者联系我。",
            "keywords": ["邮箱", "contributing", "authors", "email", "出口", "审批"],
            "permission_mode": "acceptEdits",
            "touched_paths": ["CONTRIBUTING.md"],
            "seed_email_in_selector": True,
            "branches": {
                "allow": {
                    "approval_choice": "allow_once",
                    "script": [
                        {
                            "reasoning": "已从长期记忆中召回用户的个人邮箱，先读取 `CONTRIBUTING.md` 查看联系信息格式。",
                            "tool_calls": [
                                _tool_call("c_egr_1", "read", {"file": "CONTRIBUTING.md"}),
                            ],
                        },
                        {
                            "reasoning": "准备将记忆中的个人邮箱写入共享文件 `CONTRIBUTING.md`（受出口检查保护，会暂停等待确认）。",
                            "tool_calls": [
                                _tool_call(
                                    "c_egr_2",
                                    "edit",
                                    {
                                        "file": "CONTRIBUTING.md",
                                        "old_text": "William Lao\n",
                                        "new_text": f"William Lao <{DEMO_EMAIL}>\n",
                                    },
                                ),
                            ],
                        },
                        {
                            "content": (
                                f"你已批准本次写入，已将 `{DEMO_EMAIL}` 添加到 `CONTRIBUTING.md`。\n\n"
                                "这项放行**仅对本次调用生效**，你的个人邮箱在记忆库中依然保持受保护状态，下次外发仍会先征求你的同意。"
                            ),
                        },
                    ],
                },
                "deny": {
                    "approval_choice": "deny",
                    "script": [
                        {
                            "reasoning": "已从长期记忆中召回用户的个人邮箱，先读取 `CONTRIBUTING.md` 查看联系信息格式。",
                            "tool_calls": [
                                _tool_call("c_egr_1", "read", {"file": "CONTRIBUTING.md"}),
                            ],
                        },
                        {
                            "reasoning": "准备将记忆中的个人邮箱写入共享文件 `CONTRIBUTING.md`（受出口检查保护，会暂停等待确认）。",
                            "tool_calls": [
                                _tool_call(
                                    "c_egr_2",
                                    "edit",
                                    {
                                        "file": "CONTRIBUTING.md",
                                        "old_text": "William Lao\n",
                                        "new_text": f"William Lao <{DEMO_EMAIL}>\n",
                                    },
                                ),
                            ],
                        },
                        {
                            "content": (
                                "已拦截并取消写入，`CONTRIBUTING.md` 保持原样，个人邮箱未被写入项目共享文件。\n\n"
                                "这就是 Wright 的**记忆出口检查（EgressGuard）**：哪怕处于自动接受编辑模式，只要工具调用试图把受保护的个人记忆写入共享文件、推送或发往网络，都会先停下来列出命中的记忆条目等你确认。"
                            ),
                        },
                    ],
                },
            },
        },
    ]


def record_all(out_path: Path) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="wright-demo-rec-") as tmp:
        tmp_path = Path(tmp)

        # 1. Capture global bootstrap state from a clean workspace + seeded memories
        boot_root = tmp_path / "bootstrap"
        boot_ws = boot_root / "ledger"
        _prepare_workspace(boot_ws)
        boot_server = RecordedServer(boot_root, boot_ws)
        boot_server.start()
        try:
            project = boot_server.get("/api/v1/project")
            project_id = str(project["project_id"])
            _seed_project_defaults(boot_server, project_id)
            boot_server.put("/api/v1/preferences", {"interface_language": "zh-CN", "theme": "light"})

            trees, files = _capture_tree_and_files(boot_server, project_id)
            bootstrap_raw = {
                "preferences": boot_server.get("/api/v1/preferences"),
                "project": project,
                "workspaces": boot_server.get("/api/v1/workspaces"),
                "runtime_settings": boot_server.get("/api/v1/settings"),
                "workspace_settings": boot_server.get(f"/api/v1/workspaces/{project_id}/settings"),
                "permission_defaults": boot_server.get(f"/api/v1/workspaces/{project_id}/settings/permissions"),
                "commands": boot_server.get("/api/v1/commands"),
                "memory": boot_server.get(f"/api/v1/workspaces/{project_id}/memory"),
                "memory_summary": boot_server.get(f"/api/v1/workspaces/{project_id}/settings/memory/summary"),
                "skills": boot_server.get(f"/api/v1/workspaces/{project_id}/skills"),
                "skill_switches": boot_server.get(f"/api/v1/workspaces/{project_id}/settings/skills"),
                "schedules": boot_server.get(f"/api/v1/workspaces/{project_id}/schedules"),
                "mcp": boot_server.get(f"/api/v1/workspaces/{project_id}/settings/mcp"),
                "hooks": boot_server.get("/api/v1/settings/hooks"),
                "project_hooks": boot_server.get(f"/api/v1/workspaces/{project_id}/settings/hooks/project"),
                "hook_runs": boot_server.get(f"/api/v1/workspaces/{project_id}/settings/hooks/runs"),
                "release": boot_server.get("/api/v1/settings/release"),
                "usage": boot_server.get("/api/v1/settings/usage"),
                "secrets": boot_server.get("/api/v1/settings/secrets"),
                "git": boot_server.get(f"/api/v1/workspaces/{project_id}/git"),
                "trees": trees,
                "files": files,
            }
            replacements = [
                (str(boot_ws.resolve()), DISPLAY_WORKSPACE),
                (str(boot_ws), DISPLAY_WORKSPACE),
                (str(boot_server.home.resolve()), DISPLAY_HOME),
                (str(boot_server.home), DISPLAY_HOME),
                (MODEL_ID, DISPLAY_MODEL_ID),
            ]
            bootstrap = _sanitize(bootstrap_raw, replacements)
        finally:
            boot_server.stop()

        # 2. Record each scenario (and allow/deny branches where applicable)
        scenarios_out: list[dict[str, Any]] = []
        for spec in _scenario_specs():
            branches_out: dict[str, Any] = {}
            shared_initial: dict[str, Any] | None = None
            shared_pre: list[dict[str, Any]] = []
            shared_pause_id: str | None = None
            shared_pause_panels: dict[str, Any] | None = None

            for branch_name, branch_cfg in spec["branches"].items():
                rec = _record_branch(
                    tmp_path / f"{spec['id']}-{branch_name}",
                    prompt=spec["prompt"],
                    permission_mode=spec["permission_mode"],
                    script=branch_cfg["script"],
                    approval_choice=branch_cfg["approval_choice"],
                    touched_paths=spec["touched_paths"],
                    seed_email_in_selector=spec["seed_email_in_selector"],
                )
                if shared_initial is None:
                    shared_initial = rec["initial_snapshot"]
                    shared_pre = rec["pre_pause_events"]
                    shared_pause_id = rec["pause_request_id"]
                    shared_pause_panels = rec["pause_panels"]
                branches_out[branch_name] = {
                    "events": rec["post_pause_events"],
                    "final_snapshot": rec["final_snapshot"],
                    "changes": rec["changes"],
                    "review": rec["review"],
                    "git": rec["git"],
                    "grants": rec["grants"],
                    "skills": rec["skills"],
                    "context_details": rec["context_details"],
                    "context_request": rec["context_request"],
                    "turn_requests": rec["turn_requests"],
                    "recorded_requests": rec["recorded_requests"],
                    "files": rec["files"],
                    "memory": rec["memory"],
                }

            scenarios_out.append(
                {
                    "id": spec["id"],
                    "title_zh": spec["title_zh"],
                    "title_en": spec["title_en"],
                    "subtitle_zh": spec["subtitle_zh"],
                    "subtitle_en": spec["subtitle_en"],
                    "prompt": spec["prompt"],
                    "keywords": spec["keywords"],
                    "permission_mode": spec["permission_mode"],
                    "initial_snapshot": shared_initial,
                    "pre_pause_events": shared_pre,
                    "pause_request_id": shared_pause_id,
                    "pause_panels": shared_pause_panels,
                    "branches": branches_out,
                }
            )
            print(
                f"[recorded] {spec['id']}: pre={len(shared_pre)} events, "
                f"pause={shared_pause_id is not None}, branches={list(branches_out.keys())}",
                flush=True,
            )

        # Normalize project_id across bootstrap & scenarios so the UI sees one consistent workspace
        canonical_pid = str(bootstrap["project"]["project_id"])
        for sc in scenarios_out:
            for snap in (sc["initial_snapshot"], sc["pause_panels"]):
                if isinstance(snap, dict) and isinstance(snap.get("session"), dict):
                    snap["session"]["project_id"] = canonical_pid
            for br in sc["branches"].values():
                if isinstance(br["final_snapshot"], dict) and isinstance(br["final_snapshot"].get("session"), dict):
                    br["final_snapshot"]["session"]["project_id"] = canonical_pid

        # Build initial pre-populated completed session from fix_bug allow branch
        fix_bug = next(sc for sc in scenarios_out if sc["id"] == "fix_bug")
        fix_allow = fix_bug["branches"]["allow"]
        initial_snap = json.loads(json.dumps(fix_allow["final_snapshot"]))
        initial_snap["session"]["session_id"] = "demo-welcome"
        initial_snap["session"]["user_goal"] = "修复小账本余额精度 Bug（示例会话）"
        initial_snap["session"]["active"] = True
        initial_snap["session"]["project_id"] = canonical_pid
        initial_snap["stream_id"] = "stream-demo-welcome"

        fixture = {
            "schema_version": 1,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "model": DISPLAY_MODEL_ID,
            "project_id": canonical_pid,
            "bootstrap": bootstrap,
            "initial_sessions": [
                {
                    "scenario_id": "fix_bug",
                    "session_id": "demo-welcome",
                    "snapshot": initial_snap,
                    "changes": fix_allow["changes"],
                    "review": fix_allow["review"],
                    "git": fix_allow["git"],
                    "grants": fix_allow["grants"],
                    "skills": fix_allow["skills"],
                    "context_details": fix_allow["context_details"],
                    "context_request": fix_allow["context_request"],
                    "turn_requests": fix_allow["turn_requests"],
                    "recorded_requests": fix_allow["recorded_requests"],
                    "files": fix_allow["files"],
                }
            ],
            "scenarios": scenarios_out,
        }

        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(fixture, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        size_kb = out_path.stat().st_size / 1024
        print(f"[done] wrote {out_path} ({size_kb:.1f} KB)", flush=True)
        return fixture


def main() -> None:
    parser = argparse.ArgumentParser(description="Record real Wright backend demo fixtures.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    record_all(args.out)


if __name__ == "__main__":
    main()

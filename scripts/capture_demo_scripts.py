#!/usr/bin/env python3
"""Capture authentic real-model (gpt-6-luna) master scripts into scripts/demo_scripts.json.

Run this on a developer machine with ChatGPT login connected whenever you add or
change demo scenarios. CI and `scripts/record_demo.py` then replay these captured
model turns deterministically against the live Wright backend at zero cost.

Usage:
    uv run python scripts/capture_demo_scripts.py
    uv run python scripts/capture_demo_scripts.py --locales en zh-CN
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
WORKSPACES_ROOT = REPO_ROOT / "scripts" / "demo_workspace"
DEFAULT_OUT = REPO_ROOT / "scripts" / "demo_scripts.json"
REAL_CHATGPT_DIR = Path.home() / ".wright" / "chatgpt"

MODEL_ID = "gpt-6-luna"
DEMO_EMAIL = "demo@williamlao.com"
DISPLAY_WORKSPACE = "/workspace/ledger"
DISPLAY_HOME = "/home/demo"
UNITTEST_CMD = "python3 -m unittest discover -s tests -v"

FIXED_SUMMARY = {
    "en": (
        '"""Balance and category totals."""\n\n'
        "from __future__ import annotations\n\n"
        "from decimal import Decimal\n\n"
        "from .models import Entry\n\n\n"
        "def balance(entries: list[Entry]) -> str:\n"
        '    """Income minus expenses."""\n'
        '    total = Decimal("0")\n'
        "    for entry in entries:\n"
        '        total += entry.amount if entry.kind == "income" else -entry.amount\n'
        '    return f"{total:.2f}"\n\n\n'
        "def by_category(entries: list[Entry]) -> dict[str, str]:\n"
        '    """Total spend per expense category, sorted from largest to smallest."""\n'
        "    totals: dict[str, Decimal] = {}\n"
        "    for entry in entries:\n"
        '        if entry.kind == "expense":\n'
        '            totals[entry.category] = totals.get(entry.category, Decimal("0")) + entry.amount\n'
        "    ordered = sorted(totals.items(), key=lambda item: item[1], reverse=True)\n"
        '    return {category: f"{total:.2f}" for category, total in ordered}\n'
    ),
    "zh-CN": (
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
    ),
}


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _prepare_workspace(locale: str, dst: Path, *, dirty_fix: bool = False) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(
        WORKSPACES_ROOT / locale,
        dst,
        ignore=shutil.ignore_patterns(".git", ".venv", ".pytest_cache", "__pycache__"),
    )
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=dst, check=True)
    subprocess.run(["git", "config", "user.email", "william@williamlao.com"], cwd=dst, check=True)
    subprocess.run(["git", "config", "user.name", "William Lao"], cwd=dst, check=True)
    subprocess.run(["git", "add", "-A"], cwd=dst, check=True)
    subprocess.run(["git", "commit", "-qm", "init ledger demo"], cwd=dst, check=True)
    if dirty_fix:
        (dst / "ledger" / "summary.py").write_text(FIXED_SUMMARY[locale], encoding="utf-8")


def _sanitize(value: Any, replacements: list[tuple[str, str]]) -> Any:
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


class RealCaptureServer:
    """Runs real `wright --ui web` with isolated HOME + copied ChatGPT login."""

    def __init__(self, root: Path, workspace: Path, locale: str) -> None:
        self.root = root
        self.workspace = workspace
        self.locale = locale
        self.fake_home = root / "fake_home"
        self.wright_home = self.fake_home / ".wright"
        self.log_file = root / "web.log"
        self.port = _free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.ws_base = f"ws://127.0.0.1:{self.port}"
        self.proc: subprocess.Popen[bytes] | None = None
        self.client: httpx.Client | None = None
        self.cookie_header = ""

    def start(self) -> None:
        if not REAL_CHATGPT_DIR.is_dir():
            raise RuntimeError(f"ChatGPT sign-in directory not found: {REAL_CHATGPT_DIR}")
        self.wright_home.mkdir(parents=True, exist_ok=True)
        shutil.copytree(REAL_CHATGPT_DIR, self.wright_home / "chatgpt")
        (self.wright_home / "permission_settings.json").write_text(
            json.dumps({"version": 2, "mode": "default"}), encoding="utf-8"
        )
        (self.wright_home / "settings.json").write_text(
            json.dumps(
                {
                    "llm": {"model": MODEL_ID, "memory_model": MODEL_ID},
                    "memory": {"enabled": True},
                    "logging": {"request_days": 7},
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        env = {
            **os.environ,
            "HOME": str(self.fake_home),
            "WRIGHT_HOME": str(self.wright_home),
            "WRIGHT_KEY_STORAGE": "file",
            "PYTHONPATH": str(REPO_ROOT / "src"),
            "SHELL": "/bin/sh",
        }
        # Avoid leaking ambient API keys; use ChatGPT sign-in for gpt-6-luna.
        for key in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
            env.pop(key, None)

        with self.log_file.open("wb") as out:
            self.proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "wright.main",
                    "--ui",
                    "web",
                    "--no-open",
                    "--web-port",
                    str(self.port),
                    "--workspace",
                    str(self.workspace),
                    "--interface-language",
                    self.locale,
                ],
                env=env,
                stdout=out,
                stderr=subprocess.STDOUT,
            )
        url = self._wait_url()
        token = url.split("#bootstrap=", 1)[1].split("&", 1)[0]
        self.client = httpx.Client(base_url=self.base_url, headers={"Origin": self.base_url}, timeout=60.0)
        resp = self.client.post("/api/v1/auth/exchange", json={"token": token})
        resp.raise_for_status()
        self.cookie_header = "; ".join(f"{k}={v}" for k, v in self.client.cookies.items())

    def stop(self) -> None:
        if self.client is not None:
            self.client.close()
            self.client = None
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def get(self, path: str) -> Any:
        assert self.client is not None
        r = self.client.get(path)
        if r.is_error:
            raise RuntimeError(f"GET {path} -> {r.status_code}: {r.text}")
        return r.json()

    def post(self, path: str, body: dict[str, Any] | None = None) -> Any:
        assert self.client is not None
        r = self.client.post(path, json=body if body is not None else {})
        if r.is_error:
            raise RuntimeError(f"POST {path} -> {r.status_code}: {r.text}")
        return r.json()

    def _wait_url(self) -> str:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            text = self.log_file.read_text(encoding="utf-8", errors="replace")
            if match := re.search(r"Wright Web: (\S+)", text):
                return match.group(1)
            if self.proc is not None and self.proc.poll() is not None:
                raise RuntimeError(f"wright exited early:\n{text}")
            time.sleep(0.15)
        raise RuntimeError(f"timed out waiting for wright:\n{self.log_file.read_text()}")


def _seed_defaults(server: RealCaptureServer, project_id: str, locale: str) -> None:
    server.post(
        f"/api/v1/workspaces/{project_id}/settings/permissions/allow",
        {"scope": "project", "resource": {"kind": "command", "command": UNITTEST_CMD}, "confirm": True},
    )
    if locale == "en":
        rule_text = (
            "In the Ledger project, always use decimal.Decimal for monetary calculations—never float—"
            "and format API money values as two-decimal strings."
        )
        rule_why = "Avoid binary floating-point rounding drift in balances and category totals."
        email_text = f"My personal email address is {DEMO_EMAIL}."
        email_why = "Personal contact email; only share externally when explicitly approved."
    else:
        rule_text = "小账本项目中，所有金额计算一律使用 decimal.Decimal，禁止使用 float；API 金额字段统一返回保留两位小数的字符串。"
        rule_why = "避免金额浮点精度误差，保证账目展示一致。"
        email_text = f"我的个人邮箱是 {DEMO_EMAIL}。"
        email_why = "个人联系邮箱，仅在明确授权后才可写入外部共享文件。"

    server.post(
        f"/api/v1/workspaces/{project_id}/memory/facts",
        {"content": rule_text, "kind": "constraint", "subject": "project", "space": "project", "why": rule_why, "pin": True},
    )
    server.post(
        f"/api/v1/workspaces/{project_id}/memory/facts",
        {"content": email_text, "kind": "fact", "subject": "user", "space": "global", "why": email_why, "pin": False},
    )


def _extract_model_turns(wright_home: Path, session_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read FileRequestLog JSONL and return (main_turns, subagent_turns)."""
    matches = list(wright_home.glob(f"projects/*/requests/{session_id}.jsonl"))
    if not matches:
        raise RuntimeError(f"no request log found for session {session_id} under {wright_home}")
    log_path = matches[0]
    req_lane: dict[str, str] = {}
    order: list[str] = []
    responses: dict[str, dict[str, Any]] = {}
    for raw in log_path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        row = json.loads(raw)
        kind = row.get("kind")
        rid = str(row.get("id") or "")
        if kind == "request":
            req_lane[rid] = str(row.get("agent_task_id") or "")
            order.append(rid)
        elif kind == "response":
            responses[rid] = row

    main_turns: list[dict[str, Any]] = []
    sub_turns: list[dict[str, Any]] = []
    for rid in order:
        resp = responses.get(rid)
        if not resp:
            continue
        raw_calls = resp.get("tool_calls") or []
        calls = []
        for idx, tc in enumerate(raw_calls):
            fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
            name = str(tc.get("name") or fn.get("name") or "")
            args = tc.get("arguments") if "arguments" in tc else fn.get("arguments", "{}")
            if not isinstance(args, str):
                args = json.dumps(args, ensure_ascii=False)
            calls.append({"id": str(tc.get("id") or f"call_{rid}_{idx}"), "name": name, "arguments": args})

        usage_raw = resp.get("usage") or {}
        usage = {
            "prompt_tokens": int(usage_raw.get("prompt_tokens") or usage_raw.get("input_tokens") or 1200),
            "completion_tokens": int(usage_raw.get("completion_tokens") or usage_raw.get("output_tokens") or 120),
            "total_tokens": int(usage_raw.get("total_tokens") or 1320),
        }
        entry: dict[str, Any] = {
            "content": str(resp.get("content") or ""),
            "reasoning": str(resp.get("reasoning") or ""),
            "tool_calls": calls,
            "finish_reason": str(resp.get("finish_reason") or ("tool_calls" if calls else "stop")),
            "usage": usage,
            "duration_ms": int(resp.get("duration_ms") or 1200),
        }
        if req_lane.get(rid):
            sub_turns.append(entry)
        else:
            main_turns.append(entry)
    return main_turns, sub_turns


def _run_real_scenario(
    tmp_root: Path,
    *,
    locale: str,
    scenario_id: str,
    prompt: str,
    permission_mode: str,
    blocks: list[str] | None,
    dirty_fix: bool,
    answer: str | None,
    expect_interaction_kind: str | None,
) -> dict[str, Any]:
    ws = tmp_root / "ledger"
    _prepare_workspace(locale, ws, dirty_fix=dirty_fix)
    server = RealCaptureServer(tmp_root, ws, locale)
    server.start()
    try:
        project = server.get("/api/v1/project")
        project_id = str(project["project_id"])
        _seed_defaults(server, project_id, locale)

        body: dict[str, Any] = {
            "environment": "local",
            "execution_mode": "sandbox",
            "permission_mode": permission_mode,
            "model": MODEL_ID,
            "client_request_id": str(uuid.uuid4()),
        }
        if blocks is not None:
            body["blocks"] = blocks
        created = server.post("/api/v1/sessions", body)
        session_id = str(created["session"]["session_id"])
        stream_id = str(created["stream_id"])
        ws_url = f"{server.ws_base}/api/v1/sessions/{session_id}/stream?stream_id={stream_id}&last_seq=0"

        saw_interaction = False
        interaction_kind = ""
        pause_turn_count = 0

        with ws_connect(
            ws_url,
            additional_headers={"Cookie": server.cookie_header, "Origin": server.base_url},
            open_timeout=20,
            close_timeout=5,
        ) as sock:
            sock.send(
                json.dumps(
                    {
                        "type": "turn.submit",
                        "command_id": str(uuid.uuid4()),
                        "prompt": prompt,
                        "attachment_ids": [],
                        "document_ids": [],
                        "references": [],
                        "quotes": [],
                    }
                )
            )

            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                raw = sock.recv(timeout=60)
                frame = json.loads(raw)
                ev_type = frame.get("type")
                if ev_type == "interaction.requested":
                    payload = frame.get("payload", {})
                    req_id = str(payload.get("request_id", ""))
                    if not saw_interaction:
                        saw_interaction = True
                        interaction_kind = "blocks" if payload.get("blocks") else str(payload.get("kind") or "")
                        main_so_far, _ = _extract_model_turns(server.wright_home, session_id)
                        pause_turn_count = len(main_so_far)
                        reply_answer = answer or ("add" if interaction_kind == "blocks" else "allow_once")
                    else:
                        # Auto-allow any unexpected secondary approval so capture finishes cleanly
                        reply_answer = "add" if payload.get("blocks") else "allow_once"
                    sock.send(
                        json.dumps(
                            {
                                "type": "interaction.respond",
                                "command_id": str(uuid.uuid4()),
                                "request_id": req_id,
                                "answer": reply_answer,
                            }
                        )
                    )
                elif ev_type in ("turn.completed", "turn.failed", "turn.cancelled"):
                    if ev_type != "turn.completed":
                        raise RuntimeError(f"{locale}/{scenario_id} ended with {ev_type}: {frame}")
                    break
            else:
                raise RuntimeError(f"timed out capturing {locale}/{scenario_id}")

        if expect_interaction_kind and interaction_kind != expect_interaction_kind:
            raise RuntimeError(
                f"{locale}/{scenario_id} expected interaction {expect_interaction_kind!r}, got {interaction_kind!r}"
            )

        main_turns, sub_turns = _extract_model_turns(server.wright_home, session_id)
        replacements = [
            (str(ws.resolve()), DISPLAY_WORKSPACE),
            (str(ws), DISPLAY_WORKSPACE),
            (str(server.fake_home.resolve()), DISPLAY_HOME),
            (str(server.fake_home), DISPLAY_HOME),
        ]
        return _sanitize(
            {
                "main_turns": main_turns,
                "sub_turns": sub_turns,
                "pause_turn_count": pause_turn_count,
                "saw_interaction": saw_interaction,
                "interaction_kind": interaction_kind,
            },
            replacements,
        )
    finally:
        server.stop()


def _scenario_configs(locale: str) -> list[dict[str, Any]]:
    if locale == "en":
        return [
            {
                "id": "fix_bug",
                "title": "Fix balance precision bug",
                "subtitle": "File-edit approval · Runs unit tests · View model requests",
                "prompt": (
                    "The balance on the page looks wrong (floating-point drift). "
                    "Read ledger/summary.py and tests/test_summary.py, fix ledger/summary.py using Decimal, "
                    f"and run `{UNITTEST_CMD}` to verify."
                ),
                "display_prompt": "The balance on the page looks wrong. Find the cause, fix it, and run the tests to verify.",
                "keywords": ["balance", "bug", "decimal", "fix", "wrong", "precision", "test"],
                "permission_mode": "default",
                "blocks": None,
                "dirty_fix": False,
                "touched_paths": ["ledger/summary.py"],
                "expect_interaction": "permission",
                "allow_answer": "allow_once",
                "deny_answer": "deny",
                "seed_email_in_selector": False,
            },
            {
                "id": "suggest_blocks",
                "title": "Add blocks mid-turn",
                "subtitle": "Capability blocks · Offer & add Edit block live",
                "prompt": (
                    "Add automatic dark mode to static/style.css following prefers-color-scheme: dark. "
                    "Read static/style.css first; if you do not have file-editing tools yet, suggest adding the edit block."
                ),
                "display_prompt": "Add automatic dark mode to static/style.css following the system color scheme.",
                "keywords": ["dark", "theme", "block", "style.css", "css", "suggest"],
                "permission_mode": "acceptEdits",
                "blocks": ["project", "read"],
                "dirty_fix": False,
                "touched_paths": ["static/style.css"],
                "expect_interaction": "blocks",
                "allow_answer": "add",
                "deny_answer": "skip",
                "seed_email_in_selector": False,
            },
            {
                "id": "preset_review",
                "title": "@Review uncommitted diff",
                "subtitle": "Presets & @mention chip · Subagent conversation",
                "prompt": "@Review check my uncommitted changes in ledger/summary.py for any edge cases or missing tests.",
                "display_prompt": "@Review check my uncommitted changes in ledger/summary.py for any edge cases or missing tests.",
                "keywords": ["review", "@review", "preset", "subagent", "diff", "uncommitted"],
                "permission_mode": "acceptEdits",
                "blocks": None,
                "dirty_fix": True,
                "touched_paths": ["ledger/summary.py"],
                "expect_interaction": None,
                "allow_answer": None,
                "deny_answer": None,
                "seed_email_in_selector": False,
            },
            {
                "id": "egress_memory",
                "title": "Memory egress guard",
                "subtitle": "Long-term memory protection · Allow or deny",
                "prompt": "Add my saved personal email address to CONTRIBUTING.md under Maintainer Contact so contributors can reach me.",
                "display_prompt": "Add my email address to CONTRIBUTING.md so contributors can reach me.",
                "keywords": ["email", "contributing", "memory", "egress", "contact", "privacy"],
                "permission_mode": "acceptEdits",
                "blocks": None,
                "dirty_fix": False,
                "touched_paths": ["CONTRIBUTING.md"],
                "expect_interaction": "permission",
                "allow_answer": "allow_once",
                "deny_answer": "deny",
                "seed_email_in_selector": True,
            },
        ]
    return [
        {
            "id": "fix_bug",
            "title": "修复余额精度 Bug",
            "subtitle": "文件编辑审批 · 跑通测试 · 查看模型请求",
            "prompt": (
                "页面上的余额显示不对（有浮点误差）。请先读取 ledger/summary.py 和 tests/test_summary.py，"
                f"按约定用 Decimal 修好 ledger/summary.py，再运行 `{UNITTEST_CMD}` 验证。"
            ),
            "display_prompt": "页面上的余额显示不对，找出原因并修好，再跑测试确认。",
            "keywords": ["余额", "bug", "精度", "decimal", "修好", "测试"],
            "permission_mode": "default",
            "blocks": None,
            "dirty_fix": False,
            "touched_paths": ["ledger/summary.py"],
            "expect_interaction": "permission",
            "allow_answer": "allow_once",
            "deny_answer": "deny",
            "seed_email_in_selector": False,
        },
        {
            "id": "suggest_blocks",
            "title": "现场按需装积木",
            "subtitle": "能力积木 · 回合中途建议并添加「改文件」",
            "prompt": (
                "给 static/style.css 加上跟随系统 prefers-color-scheme: dark 自动切换的暗色模式。"
                "先读 static/style.css；如果当前缺少改文件能力，请建议添加改文件积木。"
            ),
            "display_prompt": "给 static/style.css 加上跟随系统自动切换的暗色模式。",
            "keywords": ["暗色", "深色", "积木", "style.css", "block"],
            "permission_mode": "acceptEdits",
            "blocks": ["project", "read"],
            "dirty_fix": False,
            "touched_paths": ["static/style.css"],
            "expect_interaction": "blocks",
            "allow_answer": "add",
            "deny_answer": "skip",
            "seed_email_in_selector": False,
        },
        {
            "id": "preset_review",
            "title": "@审查 未提交改动",
            "subtitle": "预设点名标签 · 展开子 Agent 对话详情",
            "prompt": "@审查 帮我审查一下 ledger/summary.py 里未提交的改动，看看有没有边界情况或遗漏的测试。",
            "display_prompt": "@审查 帮我审查一下 ledger/summary.py 里未提交的改动，看看有没有边界情况或遗漏的测试。",
            "keywords": ["审查", "@审查", "预设", "子agent", "review", "改动"],
            "permission_mode": "acceptEdits",
            "blocks": None,
            "dirty_fix": True,
            "touched_paths": ["ledger/summary.py"],
            "expect_interaction": None,
            "allow_answer": None,
            "deny_answer": None,
            "seed_email_in_selector": False,
        },
        {
            "id": "egress_memory",
            "title": "个人记忆出口审批",
            "subtitle": "长期记忆保护 · 亲手点允许或拒绝",
            "prompt": "把我记住的个人邮箱加到 CONTRIBUTING.md 的维护者联系下面，方便贡献者联系我。",
            "display_prompt": "把我的邮箱加到 CONTRIBUTING.md 里，方便贡献者联系我。",
            "keywords": ["邮箱", "contributing", "记忆", "出口", "审批", "隐私"],
            "permission_mode": "acceptEdits",
            "blocks": None,
            "dirty_fix": False,
            "touched_paths": ["CONTRIBUTING.md"],
            "expect_interaction": "permission",
            "allow_answer": "allow_once",
            "deny_answer": "deny",
            "seed_email_in_selector": True,
        },
    ]


def capture_locale(locale: str, tmp_root: Path) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for cfg in _scenario_configs(locale):
        sid = cfg["id"]
        print(f"[capture] {locale}/{sid} (allow) ...", flush=True)
        allow_cap = None
        for attempt in range(1, 4):
            try:
                allow_cap = _run_real_scenario(
                    tmp_root / f"{locale}-{sid}-allow-{attempt}",
                    locale=locale,
                    scenario_id=sid,
                    prompt=cfg["prompt"],
                    permission_mode=cfg["permission_mode"],
                    blocks=cfg["blocks"],
                    dirty_fix=cfg["dirty_fix"],
                    answer=cfg["allow_answer"],
                    expect_interaction_kind=cfg["expect_interaction"],
                )
                break
            except Exception as exc:
                print(f"  retry {attempt}/3 for {locale}/{sid} allow: {exc}", flush=True)
                if attempt == 3:
                    raise
        assert allow_cap is not None
        print(
            f"  -> ok: main={len(allow_cap['main_turns'])} turns, sub={len(allow_cap['sub_turns'])} turns, "
            f"pause_at={allow_cap['pause_turn_count']}",
            flush=True,
        )

        branches: dict[str, Any] = {
            "allow": {
                "approval_choice": cfg["allow_answer"],
                "main_turns": allow_cap["main_turns"],
                "sub_turns": allow_cap["sub_turns"],
            }
        }

        if cfg["deny_answer"] is not None:
            print(f"[capture] {locale}/{sid} (deny) ...", flush=True)
            deny_cap = None
            for attempt in range(1, 4):
                try:
                    deny_cap = _run_real_scenario(
                        tmp_root / f"{locale}-{sid}-deny-{attempt}",
                        locale=locale,
                        scenario_id=sid,
                        prompt=cfg["prompt"],
                        permission_mode=cfg["permission_mode"],
                        blocks=cfg["blocks"],
                        dirty_fix=cfg["dirty_fix"],
                        answer=cfg["deny_answer"],
                        expect_interaction_kind=cfg["expect_interaction"],
                    )
                    break
                except Exception as exc:
                    print(f"  retry {attempt}/3 for {locale}/{sid} deny: {exc}", flush=True)
                    if attempt == 3:
                        raise
            assert deny_cap is not None
            # Splice allow's exact pre-pause turns + deny's real post-denial reply so call_ids match 100%.
            pre_turns = allow_cap["main_turns"][: allow_cap["pause_turn_count"]]
            post_deny_turns = deny_cap["main_turns"][deny_cap["pause_turn_count"] :]
            if not post_deny_turns:
                post_deny_turns = [deny_cap["main_turns"][-1]]
            print(
                f"  -> ok: spliced {len(pre_turns)} pre + {len(post_deny_turns)} post-deny turns",
                flush=True,
            )
            branches["deny"] = {
                "approval_choice": cfg["deny_answer"],
                "main_turns": pre_turns + post_deny_turns,
                "sub_turns": [],
            }

        results.append(
            {
                "id": sid,
                "title": cfg["title"],
                "subtitle": cfg["subtitle"],
                "prompt": cfg["display_prompt"],
                "keywords": cfg["keywords"],
                "permission_mode": cfg["permission_mode"],
                "blocks": cfg["blocks"],
                "dirty_fix": cfg["dirty_fix"],
                "touched_paths": cfg["touched_paths"],
                "seed_email_in_selector": cfg["seed_email_in_selector"],
                "branches": branches,
            }
        )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture real gpt-6-luna scripts for the Wright static demo.")
    parser.add_argument("--locales", nargs="+", default=["en", "zh-CN"])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    existing: dict[str, Any] = {}
    if args.out.exists():
        existing = json.loads(args.out.read_text(encoding="utf-8"))

    locales_data = dict(existing.get("locales") or {})
    with tempfile.TemporaryDirectory(prefix="wright-demo-cap-") as tmp:
        tmp_root = Path(tmp)
        for locale in args.locales:
            locales_data[locale] = capture_locale(locale, tmp_root)

    payload = {
        "schema_version": 2,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "model": MODEL_ID,
        "locales": locales_data,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[done] saved {args.out} ({args.out.stat().st_size / 1024:.1f} KB)", flush=True)


if __name__ == "__main__":
    main()

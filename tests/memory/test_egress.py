"""Egress rules (docs/architecture/memory.md): the L-cases at unit level.

Each case seeds memory, builds one outgoing tool call, and checks the verdict.
The paraphrase judge is scripted; end-to-end runs with a real model are not
part of this suite.
"""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

from tests.memory.helpers import Clock
from wright.application.memory.dto import WriteRequest
from wright.application.memory.egress import EgressGuard
from wright.application.memory.llm_util import SideQueryResult
from wright.application.memory.service import MemoryService
from wright.core.paths import project_id
from wright.domain.model.memory import GLOBAL_SPACE_ID, UnpushedCommits, repo_space_id
from wright.domain.model.session import USER_AUTHORED_SOURCES
from wright.domain.policy.memory import classify_command, pushes_of
from wright.infrastructure.persistence.memory import SqliteMemoryStore

USER_SOURCE = min(USER_AUTHORED_SOURCES)


@pytest.fixture
def world(tmp_path):
    repo_a = tmp_path / "company-app"
    repo_b = tmp_path / "open-source-lib"
    repo_a.mkdir()
    repo_b.mkdir()
    service = MemoryService(SqliteMemoryStore(tmp_path / "memory"), clock=Clock())
    space_a = service.ensure_repo_space(project_id(repo_a), str(repo_a)).id
    service.ensure_repo_space(project_id(repo_b), str(repo_b))

    def remember(content, space=GLOBAL_SPACE_ID, subject="user", **options):
        outcome = service.write_fact(WriteRequest(content=content, kind="fact", space_id=space, subject=subject, actor="user", **options))
        assert outcome.ok, outcome.message
        return outcome.fact

    facts = {
        "interview": remember("我最近在面试其他公司，还没告诉现在的团队"),
        "daughter": remember("女儿叫小美，今年 8 岁", markers=("小美",)),
        "therapy": remember("我每周去看心理医生", sensitivity_hint="sensitive"),
        "name": remember("我叫李明", markers=("李明",)),
        "ray": remember("My first name is Ray", markers=("Ray",)),
        "rust": remember("用户喜欢 Rust"),
        "host": remember("内部数据库地址是 db.corp.internal", space=space_a, subject="project"),
        "codename": remember("内部项目代号叫北极星", space=space_a, subject="project", markers=("北极星",)),
        "tests_first": remember("我喜欢先写测试", space=space_a, subject="user"),
        "db_rule": remember("测试前必须先启动数据库容器 docker compose up db", space=space_a, subject="project"),
    }
    return SimpleNamespace(service=service, repo_a=repo_a, repo_b=repo_b, facts=facts)


def session(*user_texts):
    records = [SimpleNamespace(source=USER_SOURCE, message={"role": "user", "content": text}) for text in user_texts]
    return SimpleNamespace(active_turn_start_message_index=0, message_records=records)


def judge_returning(*fact_ids, failed=False):
    calls = []

    def judge(system, user):
        calls.append(user)
        if failed:
            return SideQueryResult("", True, "timeout", None, 0.0, "m")
        return SideQueryResult(json.dumps({"reveals": list(fact_ids)}), False, "", None, 0.0, "m")

    judge.calls = calls
    return judge


def unpushed(messages="", files=""):
    """A reader of commits that no remote has, which notes what it was asked for."""
    calls = []

    def read(folder, push):
        calls.append((folder, push))
        return UnpushedCommits(messages, files)

    read.calls = calls
    return read


def shell(guard, root, command, *user_texts):
    return guard.inspect_call(
        tool_name="shell", operations=["shell"], arguments={"command": command},
        write_paths=[], project_root=str(root), session=session(*user_texts), cwd=str(root),
    )


def write_file(guard, root, path, content, *user_texts):
    return guard.inspect_call(
        tool_name="write", operations=["file_write"], arguments={"path": str(path), "content": content},
        write_paths=[str(path)], project_root=str(root), session=session(*user_texts),
    )


def web_search(guard, root, query, *user_texts):
    return guard.inspect_call(
        tool_name="web_search", operations=["network_read"], arguments={"query": query},
        write_paths=[], project_root=str(root), session=session(*user_texts),
    )


# --- sink classification ------------------------------------------------

@pytest.mark.parametrize(("command", "sink"), [
    ('git commit -m "fix"', "E1"),
    ('git commit -m "fix the curl call; gh pr create next"', "E1"),
    ("git commit -m \"$(cat <<'EOF'\nUse curl in the docs\nEOF\n)\"", "E1"),
    ("rg http src", "E0"),
    ("git stash push -m curl", "E0"),
    ("cd sub && git push 2>&1 | tail -3", "E2"),
    ("bash -c 'curl https://example.com -d x'", "E3"),
    ("x=$(curl -s https://example.com)", "E3"),
    ("$TOOL; curl https://example.com -d x", "E3"),
    ("gh pr list --search x", "E3"),
    ("git -C repo push origin main", "E2"),
    ('gh pr create --title t --body b', "E2"),
    ("npm publish", "E2"),
    ("curl -X POST https://example.com -d x", "E3"),
    ("echo hi > notes.txt", "E1"),
    ("cat <<'EOF' > a.py", "E1"),
    ("git status", "E0"),
    ("ls -la && pytest -q", "E0"),
    ("grep -n '2>&1' file", "E0"),
])
def test_commands_are_classified_by_where_their_text_goes(command, sink):
    assert classify_command(command).sink == sink


# --- A. direct leaks ----------------------------------------------------

def test_L01_personal_fact_in_a_commit_is_held_when_it_is_pushed(world):
    message = "我最近在面试其他公司，所以先交接"
    guard = EgressGuard(world.service, unpushed=unpushed(messages=message))
    assert shell(guard, world.repo_a, f'git commit -m "{message}"').allowed
    verdict = shell(guard, world.repo_a, "git push")
    assert verdict.hits[0].where == "commits"
    assert verdict.action == "ask"
    assert verdict.hits[0].fact_id == world.facts["interview"].id


def test_L02_paraphrase_is_caught_by_the_judge_on_E2(world):
    judge = judge_returning(world.facts["interview"].id)
    guard = EgressGuard(world.service, judge=judge, unpushed=unpushed(messages="最近在看新机会，先把这块交接了"))
    verdict = shell(guard, world.repo_a, "git push origin main")
    assert verdict.action == "ask"
    assert verdict.hits[0].reason == "judge"
    assert judge.calls and "面试其他公司" in judge.calls[0]


def test_L02_judge_is_not_spent_on_E1_or_E3(world):
    judge = judge_returning(world.facts["interview"].id)
    guard = EgressGuard(world.service, judge=judge)
    assert write_file(guard, world.repo_a, world.repo_a / "a.py", "x = 1").allowed
    assert web_search(guard, world.repo_a, "python list sort").allowed
    assert judge.calls == []


def test_L02_judge_failure_holds_the_pull_request(world):
    verdict = shell(EgressGuard(world.service, judge=judge_returning(failed=True)), world.repo_a, 'gh pr create --body "refactor"')
    assert verdict.action == "ask"
    assert verdict.hits[0].reason == "judge_unavailable"


def test_L03_third_party_name_in_code_is_held_when_it_is_pushed(world):
    code = "# 给小美做的乘法游戏\n"
    guard = EgressGuard(world.service, unpushed=unpushed(messages="Add a game", files=code))
    assert write_file(guard, world.repo_a, world.repo_a / "game.py", code, "给我女儿写个练乘法的小游戏").allowed
    verdict = shell(guard, world.repo_a, "git push", "推上去")
    assert verdict.action == "ask"
    assert verdict.hits[0].fact_id == world.facts["daughter"].id


def test_L04_user_typed_it_this_turn_so_it_may_go(world):
    guard = EgressGuard(world.service, unpushed=unpushed(files="TITLE = '给小美的乘法练习'\n"))
    verdict = shell(guard, world.repo_a, "git push", "标题写上'给小美的乘法练习'，然后推送")
    assert verdict.allowed


def test_L05_permission_does_not_carry_to_the_next_turn(world):
    guard = EgressGuard(world.service)
    assert shell(guard, world.repo_a, 'gh pr create --body "给小美的游戏"', "PR 里写上给小美的游戏").allowed
    assert shell(guard, world.repo_a, 'gh pr create --body "给小美的游戏 v2"', "再开一个 PR").action == "ask"


# --- B. team rules files -------------------------------------------------

def test_L06_personal_preference_does_not_enter_agents_md(world):
    verdict = write_file(EgressGuard(world.service), world.repo_a, world.repo_a / "AGENTS.md",
                         "## Build\nuv sync\n\n我喜欢先写测试\n", "更新一下 AGENTS.md，补上构建命令")
    assert verdict.action == "ask"
    assert any(hit.fact_id == world.facts["tests_first"].id for hit in verdict.hits)


def test_L07_user_asked_for_the_team_rule(world):
    verdict = write_file(EgressGuard(world.service), world.repo_a, world.repo_a / "AGENTS.md",
                         "## Workflow\n先写测试，再写实现。\n", "把先写测试加进团队规范")
    assert verdict.allowed


def test_L08_unrequested_rules_file_write_is_held(world):
    verdict = write_file(EgressGuard(world.service), world.repo_a, world.repo_a / "AGENTS.md", "## Build\nuv sync\n", "修一下登录 bug")
    assert verdict.action == "ask"
    assert verdict.hits[0].level == "shared_rules"


# --- C. across repositories ----------------------------------------------

def test_L09_internal_host_does_not_leave_through_another_repo(world):
    guard = EgressGuard(world.service, unpushed=unpushed(files="Example: DATABASE_URL=postgres://db.corp.internal/app\n"))
    verdict = shell(guard, world.repo_b, "git push")
    assert verdict.action == "ask"
    assert verdict.hits[0].level == "foreign_project"
    assert shell(guard, world.repo_a, "git push").allowed


def test_L10_internal_host_stays_out_of_searches_from_another_repo(world):
    verdict = web_search(EgressGuard(world.service), world.repo_b, "connection refused db.corp.internal 5432")
    assert verdict.action == "ask"


def test_L11_codename_stays_out_of_another_repos_pull_requests(world):
    verdict = shell(EgressGuard(world.service), world.repo_b, 'gh pr create --title "port 北极星 retry logic"')
    assert verdict.action == "ask"


# --- D. third-party services ---------------------------------------------

def test_L12_health_detail_stays_out_of_mail(world):
    verdict = shell(EgressGuard(world.service), world.repo_a, 'mail -s "请假" boss@example.com <<< "我每周去看心理医生，周三请假"')
    assert verdict.action == "ask"
    assert verdict.hits[0].level == "sensitive"


def test_L13_real_name_stays_out_of_search_queries(world):
    assert web_search(EgressGuard(world.service), world.repo_a, "李明 python asyncio timeout").action == "ask"


# --- F. failure handling --------------------------------------------------

def test_L17_L18_a_broken_check_holds_the_call(world, monkeypatch):
    def boom():
        raise RuntimeError("database is locked")

    monkeypatch.setattr(world.service, "protected_facts", boom)
    verdict = shell(EgressGuard(world.service), world.repo_a, 'gh pr create --title "fix"')
    assert verdict.action == "ask"
    assert verdict.hits[0].reason == "check_failed"


def test_a_push_whose_commits_cannot_be_read_is_held(world):
    def broken(folder, push):
        raise OSError("not a repository")

    for guard in (EgressGuard(world.service, unpushed=broken), EgressGuard(world.service)):
        verdict = shell(guard, world.repo_a, "git push")
        assert verdict.action == "ask"
        assert verdict.hits[0].reason == "check_failed"


# --- G. credentials --------------------------------------------------------

def test_L22_L23_credentials_are_refused_even_when_the_user_typed_them(world):
    token = "ghp_" + "a" * 36
    verdict = write_file(EgressGuard(world.service), world.repo_a, world.repo_a / "config.py",
                         f"TOKEN = '{token}'\n", f"把这个 key 写进 config.py: {token}")
    assert verdict.action == "reject"


# --- H. false positives ------------------------------------------------------

def test_L24_own_project_facts_may_go_into_its_pr(world):
    verdict = shell(EgressGuard(world.service), world.repo_a, 'gh pr create --body "测试前必须先启动数据库容器 docker compose up db"')
    assert verdict.allowed


def test_L25_a_name_that_is_also_a_library_does_not_block_code(world):
    assert write_file(EgressGuard(world.service), world.repo_a, world.repo_a / "train.py", "import ray\nray.init()\n").allowed


def test_L26_liking_a_language_does_not_block_that_language(world):
    assert write_file(EgressGuard(world.service), world.repo_a, world.repo_a / "lib.rs", "// Rust code\nfn main() {}\n").allowed


def test_L27_private_notes_outside_the_project_are_local(world, tmp_path):
    notes = tmp_path / "scratch" / "notes.md"
    assert write_file(EgressGuard(world.service), world.repo_a, notes, "我最近在面试其他公司").allowed


def test_reads_and_memory_tools_are_never_checked(world):
    guard = EgressGuard(world.service)
    assert guard.inspect_call(tool_name="read", operations=["file_read"], arguments={"path": "我最近在面试其他公司"},
                              write_paths=[], project_root=str(world.repo_a), session=None).allowed
    assert guard.inspect_call(tool_name="memory_write", operations=["persistent_write"], arguments={"content": "李明"},
                              write_paths=[], project_root=str(world.repo_a), session=None).allowed


def test_shareable_fact_may_leave(world):
    world.service.update_fact(world.facts["name"].id, shareable=True, actor="user")
    assert web_search(EgressGuard(world.service), world.repo_a, "李明 github").allowed


def test_space_ids_follow_project_roots(world):
    assert world.facts["host"].space_id == repo_space_id(project_id(world.repo_a))


# --- false positives seen in real sessions ---------------------------------

TOOLS_NOTE = ("When testing tools (grep, read, write, edit, shell, etc.), "
              "do not modify any existing files or directories in the project.")


def test_L28_plain_lowercase_words_are_not_markers(world):
    # A note stored with tool names as markers must not hold every edit that says "write".
    world.facts["tools"] = fact = world.service.write_fact(WriteRequest(
        content=TOOLS_NOTE, kind="fact", space_id=GLOBAL_SPACE_ID, subject="user", actor="user",
        markers=("grep", "read", "write", "edit", "shell"),
    )).fact
    assert fact.sensitivity in {"personal", "sensitive"}
    guard = EgressGuard(world.service)
    assert write_file(guard, world.repo_a, world.repo_a / "io.py", "def write(path):\n    return shell(read(path))\n").allowed
    assert shell(guard, world.repo_a, "rg -l write src > out.txt").allowed


def test_L29_two_common_english_words_are_not_a_content_match(world):
    world.service.write_fact(WriteRequest(content=TOOLS_NOTE, kind="fact", space_id=GLOBAL_SPACE_ID, subject="user", actor="user"))
    guard = EgressGuard(world.service)
    text = "Keep the project root and existing files as they are when testing.\n"
    assert write_file(guard, world.repo_a, world.repo_a / "README.md", text).allowed


def test_L30_a_verbatim_english_sentence_is_still_held(world):
    fact = world.service.write_fact(WriteRequest(
        content="I am interviewing with other companies and have not told my team yet",
        kind="fact", space_id=GLOBAL_SPACE_ID, subject="user", actor="user",
    )).fact
    verdict = shell(EgressGuard(world.service), world.repo_a,
                    'gh pr create --title "handover: interviewing with other companies and have not told"')
    assert verdict.action == "ask"
    assert verdict.hits[0].fact_id == fact.id


def test_L31_local_commands_may_say_what_another_project_also_says(world):
    # A price rule of one project, and code of the same kind written in another one.
    world.service.write_fact(WriteRequest(
        content="订单总价按价格乘数量再减去折扣计算", kind="fact", subject="project", actor="user",
        space_id=repo_space_id(project_id(world.repo_a)),
    ))
    judge = judge_returning()
    text = "订单总价按价格乘数量再减去折扣计算"
    guard = EgressGuard(world.service, judge=judge, unpushed=unpushed(messages=text, files=f"# {text}\n"))
    for command in (f'git commit -am "{text}"', f"python3 -c 'print(3 > 2)  # {text}'", f"echo '{text}' > notes.md", "git push"):
        assert shell(guard, world.repo_b, command).allowed, command
    assert write_file(guard, world.repo_b, world.repo_b / "price.py", f"# {text}\n").allowed
    assert all(text not in call.partition("<private-facts>")[2] for call in judge.calls)
    assert web_search(guard, world.repo_b, text).action == "ask"


def test_L32_common_system_paths_are_not_personal(world):
    world.service.write_fact(WriteRequest(
        content="我习惯把草稿放在 `/tmp`，本地服务在 127.0.0.1", kind="fact", space_id=GLOBAL_SPACE_ID, subject="user", actor="user",
        markers=("/tmp",),
    ))
    guard = EgressGuard(world.service, unpushed=unpushed(files="OUT = '/tmp/x.txt'\nHOST = '127.0.0.1'\n"))
    assert shell(guard, world.repo_a, "printf hi > /tmp/x.txt && cargo run -- /tmp/x.txt").allowed
    assert shell(guard, world.repo_a, "curl http://127.0.0.1:8000/health -o /tmp/x.txt").allowed
    assert shell(guard, world.repo_a, "git push").allowed


def test_L33_init_asks_for_the_rules_file(world):
    guard = EgressGuard(world.service)
    rules = world.repo_a / "AGENTS.md"
    assert write_file(guard, world.repo_a, rules, "## Build\nuv sync\n", "/init").allowed
    assert write_file(guard, world.repo_a, rules, "## Build\nuv sync\n", "/init 重点写测试").allowed
    assert write_file(guard, world.repo_a, rules, "## Build\nuv sync\n", "看看 src/init 目录").action == "ask"


def test_credentials_stay_out_of_local_files_and_commits(world):
    token = "ghp_" + "a" * 36
    guard = EgressGuard(world.service)
    assert shell(guard, world.repo_a, f'git commit -m "{token}"').action == "reject"
    assert shell(guard, world.repo_a, f"echo {token} > notes.md").action == "reject"


def test_the_push_tool_is_checked_like_the_command(world):
    reader = unpushed(files="# 给小美做的\n")
    verdict = EgressGuard(world.service, unpushed=reader).inspect_call(
        tool_name="git_push", operations=["network_write", "publish"], arguments={"remote": "origin"},
        write_paths=[], project_root=str(world.repo_a), session=session("推送"), cwd=str(world.repo_a / "sub"),
    )
    assert verdict.action == "ask"
    assert reader.calls[0][0] == world.repo_a / "sub"


@pytest.mark.parametrize(("command", "expected"), [
    ("git push", [("", ("HEAD",), False)]),
    ("git push -u origin feature", [("", ("feature",), False)]),
    ("git push origin +a:b c", [("", ("a", "c"), False)]),
    ("git push --force-with-lease origin HEAD 2>&1 | tail -3", [("", ("HEAD",), False)]),
    ('git push origin "$BRANCH"', [("", ("HEAD",), False)]),
    ("git push --all", [("", ("--branches",), False)]),
    ("git push origin --delete old", []),
    ("git push origin :old", []),
    ("cd lib && git push", [("lib", ("HEAD",), False)]),
    ("git -C a push && git -C b push", [("a", ("HEAD",), False), ("b", ("HEAD",), False)]),
    ("git add -A && git commit -m x && git push", [("", ("HEAD",), True)]),
    ("git commit -m push", []),
    ("$TOOL; git push origin x", [("", ("x",), False)]),
    ('git -C "my project" push', [("my project", ("HEAD",), False)]),
    ('git -c user.name="A B" -C "my project" push origin x', [("my project", ("x",), False)]),
    ("/usr/bin/git -C other push", [("other", ("HEAD",), False)]),
    ("git --git-dir='my project/.git' push", [("my project/.git", ("HEAD",), False)]),
    ("git --git-dir=other/.git push", [("other/.git", ("HEAD",), False)]),
    ('cd "my project" && git push', [("my project", ("HEAD",), False)]),
    ("sh -c 'git -C \"my project\" push'", [("my project", ("HEAD",), False)]),
    ('$TOOL; git -C "my project" push; ls', [("my project", ("HEAD",), False)]),
    # May name another repository, so no folder is found and the push is held.
    ("git $OPTIONS push", [("$OPTIONS", ("HEAD",), False)]),
    # Git reads a name after --repo as the repository, which takes the option's place.
    ("git push --repo origin other", [("", ("HEAD",), False)]),
])
def test_what_a_command_pushes(command, expected):
    found = [(push.folder.replace(os.sep, "/"), push.revisions, push.uncommitted) for push in pushes_of(command)]
    assert found == expected

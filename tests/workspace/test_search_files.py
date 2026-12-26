import subprocess
from pathlib import Path

from wright.application.workspace import search
from wright.application.workspace.search import resolve_file_references, search_files


def test_search_files_empty_query_lists_project_files(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "alpha.txt").write_text("a", encoding="utf-8")
    nested = root / "src"
    nested.mkdir()
    (nested / "beta.ts").write_text("b", encoding="utf-8")

    browse = search_files(root, "", limit=10)
    paths = {item["path"] for item in browse}
    assert paths == {"alpha.txt", "src/beta.ts"}

    filtered = search_files(root, "beta", limit=10)
    assert [item["path"] for item in filtered] == ["src/beta.ts"]


def test_resolve_file_references_skips_ignored_worktrees_and_disambiguates_context(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
    (root / ".gitignore").write_text(".claude/\n", encoding="utf-8")
    (root / "AGENTS.md").write_text("root", encoding="utf-8")
    (root / "web" / "src").mkdir(parents=True)
    (root / "web" / "AGENTS.md").write_text("web", encoding="utf-8")
    (root / "web" / "index.html").write_text("web", encoding="utf-8")
    (root / "web" / "src" / "App.tsx").write_text("app", encoding="utf-8")
    (root / "static").mkdir()
    (root / "static" / "index.html").write_text("built", encoding="utf-8")
    (root / ".claude" / "worktrees" / "wt1" / "web" / "src").mkdir(parents=True)
    (root / ".claude" / "worktrees" / "wt1" / "web" / "src" / "App.tsx").write_text("dup", encoding="utf-8")

    # Without context: unique bare file resolves, ambiguous ones return None.
    plain = resolve_file_references(
        root,
        ["App.tsx", "AGENTS.md", "web/AGENTS.md", "src/missing.ts", "../escape.txt"],
    )
    assert plain == {
        "App.tsx": "web/src/App.tsx",
        "AGENTS.md": None,
        "web/AGENTS.md": "web/AGENTS.md",
        "src/missing.ts": None,
        "../escape.txt": None,
    }

    # With listed directory context (`web`), ambiguous files resolve to `web/`.
    contextual = resolve_file_references(
        root,
        ["AGENTS.md", "index.html", "App.tsx"],
        context_paths=["web", "web/src"],
    )
    assert contextual == {
        "AGENTS.md": "web/AGENTS.md",
        "index.html": "web/index.html",
        "App.tsx": "web/src/App.tsx",
    }


def test_search_files_reaches_the_end_of_a_large_checkout_and_stats_only_matches(tmp_path, monkeypatch):
    names = [f"src/file_{number:05d}.py" for number in range(6_000)]
    (tmp_path / "src").mkdir()
    (tmp_path / names[-1]).write_text("x", encoding="utf-8")
    monkeypatch.setattr(search, "_git_paths", lambda root: names)
    asked = []
    is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda self: asked.append(self) or is_file(self))

    assert [item["path"] for item in search_files(tmp_path, "FILE_05999")] == [names[-1]]
    assert len(asked) == 1


def test_a_name_that_matches_comes_before_a_folder_that_does_and_caches_are_left_out(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for name in ("checks/readme.md", "__pycache__/check.cpython-312.pyc", "node_modules/check/index.js",
                 "src/precheck.py", "src/check.py"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x", encoding="utf-8")

    assert [item["path"] for item in search_files(tmp_path, "che")] == [
        "src/check.py", "src/precheck.py", "checks/readme.md",
    ]
    assert [item["path"] for item in search_files(tmp_path, "che", limit=1)] == ["src/check.py"]


def test_a_link_means_the_file_at_the_top_and_finds_ignored_results(tmp_path):
    root = tmp_path / "repo"
    (root / "web").mkdir(parents=True)
    for name in ("AGENTS.md", "web/AGENTS.md", "web/App.tsx", "clean.csv", ".gitignore"):
        (root / name).write_text("clean.csv\n")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (tmp_path / "link").symlink_to(root)
    expected = {
        "AGENTS.md": None, "./AGENTS.md": "AGENTS.md", str(root / "AGENTS.md"): "AGENTS.md",
        str(tmp_path / "link" / "AGENTS.md"): "AGENTS.md", "./App.tsx": "web/App.tsx",
        "clean.csv": "clean.csv", "./gone.csv": None, str(tmp_path / "outside.csv"): None,
    }
    assert resolve_file_references(root, list(expected)) == expected

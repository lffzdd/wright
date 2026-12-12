import subprocess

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

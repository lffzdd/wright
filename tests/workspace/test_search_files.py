from wright.application.workspace.search import search_files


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

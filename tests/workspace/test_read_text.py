from wright.application.workspace import files
from wright.application.workspace.files import read_text


def test_an_unchanged_file_is_not_sent_again(tmp_path):
    (tmp_path / "a.txt").write_text("one")
    first = read_text(tmp_path, "a.txt")
    assert first["content"] == "one"

    again = read_text(tmp_path, "a.txt", first["version"])
    assert again["unchanged"] is True and again["content"] == ""

    (tmp_path / "a.txt").write_text("three")
    changed = read_text(tmp_path, "a.txt", first["version"])
    assert changed["content"] == "three" and "unchanged" not in changed


def test_a_large_file_is_cut_after_a_whole_line(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "MAX_READ_BYTES", 10)
    (tmp_path / "a.txt").write_text("第一\n第二\n第三\n", encoding="utf-8")
    read = read_text(tmp_path, "a.txt")
    assert read["truncated"] is True and read["content"] == "第一\n"
    assert read["size"] == 21

"""An answer in the terminal keeps the marks of a list and starts its headings at the left."""

import io
import os

from rich.console import Console

from wright.interfaces.rendering.answer_markdown import AnswerMarkdown


def _shown(text: str) -> list[str]:
    console = Console(file=io.StringIO(), width=40)
    console.print(AnswerMarkdown(text))
    return [line.rstrip() for line in console.file.getvalue().splitlines() if line.strip()]


def test_a_link_to_a_file_says_where_the_file_is():
    def drawn(text):
        return list(Console(width=100, force_terminal=True).render(AnswerMarkdown(text)))

    def text(source):
        return "".join(part.text for part in drawn(source)).strip()

    def links(source):
        return {part.style.link for part in drawn(source) if part.style and part.style.link}

    assert text("See [the entry](src/main.py:12).") == "See the entry (src/main.py:12)."
    assert text("[main.py](src/main.py)") == "main.py"
    assert links("[the entry](src/main.py)") == set()
    # Models of OpenAI write the links of their own sandbox.
    for scheme in ("sandbox:", "file://", ""):
        assert text(f"[clean.csv]({scheme}/repo/clean.csv)") == "clean.csv"
        assert links(f"[clean.csv]({scheme}/repo/my%20data/clean.csv)") == {"file:///repo/my%20data/clean.csv"}
    for address in ("file:///C:/repo/a%20b.csv:3", "sandbox:C:/repo/a%20b.csv#L3"):
        assert links(f"[a b.csv]({address})") == ({"file:///C:/repo/a%20b.csv"} if os.name == "nt" else set())
    assert (text("[docs](https://example.com/a)"), links("[docs](https://example.com/a)")) == ("docs", {"https://example.com/a"})
    assert "[a](file:///x)" in text("```\n[a](file:///x)\n```")


def test_numbered_lists_keep_their_dots_and_line_up():
    lines = _shown("9. nine\n   - inside\n10. ten, which goes on for longer than one line has room\n")
    assert lines == ["  9. nine", "      • inside", " 10. ten, which goes on for longer than", "     one line has room"]


def test_a_list_starts_with_the_number_it_was_given():
    assert _shown("3. c\n4. d") == [" 3. c", " 4. d"]


def test_headings_start_at_the_left():
    assert _shown("# Title\n\ntext\n\n## Part\n") == ["Title", "text", "Part"]


def test_code_keeps_the_background_of_the_terminal():
    console = Console(file=io.StringIO(), width=40, force_terminal=True, color_system="truecolor")
    segments = list(console.render(AnswerMarkdown("Run `app.py`:\n\n```python\nprint('ok')\n```\n")))
    assert "print" in "".join(segment.text for segment in segments)
    assert not [segment for segment in segments if segment.style and segment.style.bgcolor]


def test_a_task_list_shows_boxes_and_code_keeps_its_brackets():
    text = "- [x] done\n- [ ] open\n1. [X] first\n- [x](a.md) link\n\n```md\n- [x] example\n```\n\n- [ ] after\n"
    shown = [line.strip() for line in _shown(text)]
    assert shown == ["• ☑ done", "• ☐ open", "1. ☑ first", "• x (a.md) link", "- [x] example", "• ☐ after"]


def test_a_quote_is_not_in_a_warning_colour():
    console = Console(file=io.StringIO(), width=40, force_terminal=True, color_system="truecolor")
    quote = [part for part in console.render(AnswerMarkdown("> careful")) if "careful" in part.text]
    assert quote and all(part.style.dim and part.style.color is None for part in quote)


def test_bold_text_ends_at_chinese_punctuation():
    def drawn(source):
        parts = list(Console(width=100, force_terminal=True).render(AnswerMarkdown(source)))
        return "".join(p.text for p in parts).strip(), [p.text for p in parts if p.style and p.style.bold]

    assert drawn("**例外：**如果没有") == ("例外：如果没有", ["例外："])
    assert drawn("改用**“新名字”**后重试") == ("改用“新名字”后重试", ["“新名字”"])
    assert drawn("**结果（`a.py`）**已保存，**另外**也好")[0] == "结果（a.py）已保存，另外也好"
    assert drawn("甲 ** 乙，** 丙")[0] == "甲 ** 乙，** 丙"
    assert drawn("`**例外：**如果`")[0] == "**例外：**如果"

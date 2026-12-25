"""An answer in the terminal keeps the marks of a list and starts its headings at the left."""

import io

from rich.console import Console

from wright.interfaces.rendering.answer_markdown import AnswerMarkdown


def _shown(text: str) -> list[str]:
    console = Console(file=io.StringIO(), width=40)
    console.print(AnswerMarkdown(text))
    return [line.rstrip() for line in console.file.getvalue().splitlines() if line.strip()]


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
    assert shown == ["• ☑ done", "• ☐ open", "1. ☑ first", "• x link", "- [x] example", "• ☐ after"]


def test_a_quote_is_not_in_a_warning_colour():
    console = Console(file=io.StringIO(), width=40, force_terminal=True, color_system="truecolor")
    quote = [part for part in console.render(AnswerMarkdown("> careful")) if "careful" in part.text]
    assert quote and all(part.style.dim and part.style.color is None for part in quote)

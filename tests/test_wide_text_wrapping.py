"""Chinese text fills its lines in the terminal, and punctuation stays where it belongs."""

import io

import pytest
from rich.cells import cell_len
from rich.console import Console
from rich.markdown import Markdown

from wright.interfaces.rendering.wrapping import wrap_rich_text, wrap_textual_input

TEXT = "`Game` 在这套状态和转动函数外面管理“打乱公式”、玩家步数（见 src/cube.mjs）、撤销、一键逆序复原和计时。终端渲染只是按展开图读取状态，不参与转动计算！"


@pytest.fixture(autouse=True)
def _installed():
    wrap_rich_text()
    wrap_textual_input()


def _lines(text, width):
    console = Console(file=io.StringIO(), width=width, force_terminal=False)
    console.print(Markdown(text))
    return [line.rstrip() for line in console.file.getvalue().splitlines() if line.strip()]


@pytest.mark.parametrize("width", range(20, 60, 3))
def test_lines_are_full_and_punctuation_stays_with_its_word(width):
    lines = _lines(TEXT, width)
    assert "".join(lines).replace(" ", "") == TEXT.replace("`", "").replace(" ", "")
    assert all(cell_len(line) <= width for line in lines)
    # Only a path or a word with its punctuation may leave a gap.
    assert all(cell_len(line) >= width - 14 for line in lines[:-1])
    assert not any(line[0] in "，。、！）”" for line in lines)
    assert not any(line[-1] in "（“" for line in lines)
    assert any("src/cube.mjs" in line for line in lines)


def test_a_sentence_goes_on_behind_an_english_word():
    assert _lines("`Game` 在这套状态和转动函数外面管理打乱公式和计时", 30)[0].startswith("Game 在这套状态")


def test_text_without_chinese_wraps_as_before():
    assert _lines("one two-three don’t “quote” four", 14) == ["one two-three", "don’t “quote”", "four"]


def test_the_message_box_breaks_the_same_way():
    from textual._wrap import compute_wrap_offsets

    text = "修 bug 的时候先写一个能复现问题的失败测试，再改代码"
    first = compute_wrap_offsets(text, 20, 4)[0]
    assert cell_len(text[:first]) >= 18
    assert compute_wrap_offsets("one two three", 8, 4) == [8]


def test_both_libraries_still_split_where_this_module_expects():
    import rich._wrap
    import textual._wrap

    assert rich._wrap.words.breaks_wide_text and textual._wrap.chunks.breaks_wide_text
    assert list(rich._wrap.words("a 你好")) == [(0, 2, "a "), (2, 3, "你"), (3, 4, "好")]

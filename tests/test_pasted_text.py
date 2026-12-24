"""Long texts pasted into the input line of a terminal."""

from types import SimpleNamespace

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from textual.events import Paste

from wright.domain.model.session import Session
from wright.interfaces.cli.main_prompt import main_prompt
from wright.interfaces.i18n import t
from wright.interfaces.pasted_text import PastedTexts, marker_length
from wright.interfaces.tui.app import WrightTUI
from wright.interfaces.tui.blocks import UserBlock
from wright.interfaces.tui.composer import MultilineComposer
from wright.interfaces.tui.renderer import TUIRenderer

LOG = "\n".join(f"line {number} [/x]" for number in range(45))
MARKER = "[Pasted text #1 +45 lines]"


def test_only_a_long_text_is_folded_and_comes_back_whole():
    texts = PastedTexts()
    assert texts.fold("a\nb") == "a\nb"
    assert texts.fold(LOG) == MARKER
    assert texts.fold(f"{'x' * 2000}{MARKER}") == "[Pasted text #2 2026 characters]"
    assert texts.unfold(f"why {MARKER}?") == f"why {LOG}?"
    # A marker inside a pasted text is part of that text.
    assert texts.unfold("[Pasted text #2 2026 characters]").endswith(MARKER)
    assert texts.unfold("[Pasted text #9 +3 lines]") == "[Pasted text #9 +3 lines]"


def test_a_backspace_takes_a_marker_only_right_behind_it():
    assert marker_length(f"see {MARKER}") == len(MARKER)
    assert marker_length("see [Image #12]") == len("[Image #12]")
    assert marker_length(f"{MARKER} ") == marker_length("a]") == 0


def test_the_cli_folds_a_paste_and_keeps_it_whole_in_the_history():
    kept, texts = [], PastedTexts()
    prompts = SimpleNamespace(entries=list, add=kept.append)
    paste = f"\x1b[200~{LOG}\x1b[201~"
    with create_pipe_input() as typed, create_app_session(input=typed, output=DummyOutput()):
        session = main_prompt(prompts, None, texts)
        typed.send_text(f"why {paste}\r")
        assert session.prompt("> ") == f"why {MARKER}"
        typed.send_text(f"why {paste}\x7f\x7f\r")
        assert session.prompt("> ") == "why"
    assert kept == [f"why {LOG}", "why"]


@pytest.mark.anyio
async def test_the_tui_folds_a_paste_and_sends_it_whole(monkeypatch, tmp_path):
    sent = []
    fake = SimpleNamespace(
        start=lambda: None, close=lambda **_kw: None, history=list, skills=list, session_id="s",
        submit=lambda text, _command_id, **_files: sent.append(text) or {}, runner=SimpleNamespace(thread=None),
    )
    state = Session.create("root", tmp_path)
    app = WrightTUI(SimpleNamespace(renderer=TUIRenderer(), session_state=state, resumed=False), service=fake)
    monkeypatch.setattr(app, "_refresh_status", lambda: None)
    async with app.run_test(size=(80, 40)) as pilot:
        composer = app.query_one(MultilineComposer)
        composer.focus()
        app.post_message(Paste(LOG))
        await pilot.pause()
        assert composer.text == MARKER
        await pilot.press("backspace")
        assert composer.text == ""
        app.post_message(Paste(LOG))
        await pilot.pause()
        await pilot.press(*" why", "enter")
        await pilot.pause()
        assert sent == [f"{LOG} why"]
        await pilot.press("up")
        assert composer.text == "[Pasted text #2 +45 lines] why"

        block = app.query_one(UserBlock)
        shown = str(block.render())
        assert "line 4 [/x]" in shown and "line 5 " not in shown and "line 39 " not in shown
        assert shown.endswith(f"{t('tui.message.more')}\n" + "\n".join(LOG.splitlines()[-5:]) + " why")
        [row] = [row for row in range(block.size.height) if t("tui.message.more") in block.render_line(row).text]
        await pilot.click(UserBlock, offset=(block.gutter.left + 4, row + block.gutter.top))
        await pilot.pause()
        assert "line 20 [/x]" in str(block.render()) and t("tui.message.less") in str(block.render())

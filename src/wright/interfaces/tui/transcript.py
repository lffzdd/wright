"""The conversation as a list of entries that the keyboard can walk, open and copy.

Like the scrollback of Grok Build: Tab goes there and back, the arrows choose an entry, and a letter goes on
writing the message. Calls that only look at something fold into one row, such as "Read 3 files, searched 2 times".
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any, ClassVar

from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.content import Content
from textual.events import Click, Key
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Collapsible, Static

from ..i18n import t
from .blocks import (
    AssistantBlock,
    Card,
    ReasoningBlock,
    SystemBlock,
    ToolBlock,
    UserBlock,
    fold_in_place,
)
from .format import row_title
from .styles import RED, SOFT

# What only looks. The rest changes something or takes long, and keeps a row of its own.
_LOOKS = ("read", "grep", "glob", "ls", "web_search", "web_fetch")
_SMALLEST_GROUP = 2


class Asked(Static):
    """Pins the message that the visible output belongs to, once it has scrolled out at the top."""

    class Chosen(Message):
        def __init__(self, message: UserBlock) -> None:
            super().__init__()
            self.message = message

    def __init__(self) -> None:
        super().__init__("", id="asked", markup=False)
        self.display = False
        self._block: UserBlock | None = None

    def show(self, block: UserBlock | None) -> None:
        self._block = block
        self.display = block is not None
        if block is not None:
            self.update(Content.assemble(("❯ ", SOFT), " ".join(block.copy_text().split())))

    def on_click(self) -> None:
        if self._block is not None:
            self.post_message(self.Chosen(self._block))


class GroupRow(Static):
    """Stands for calls in a row that only looked at something. Opens to show them."""

    def __init__(self) -> None:
        super().__init__(classes="group", markup=False)
        self.members: list[ToolBlock] = []
        self._hidden: list[Widget] = []
        self.open = False

    def hold(self, members: Sequence[ToolBlock], between: Sequence[Widget]) -> None:
        self.members = list(members)
        self._hidden = [*members, *between]
        for member in self.members:
            member.group = self
        self.show(self.open)

    def show(self, opened: bool) -> None:
        self.open = opened
        for block in self._hidden:
            block.display = opened
            block.add_class("member")
        self.draw()

    def draw(self) -> None:
        tools = [member.tool for member in self.members]
        count = Counter(tool.name for tool in tools)
        said = t("tool.group.join").join(
            t(f"tool.group.{name}.{'one' if number == 1 else 'many'}", count=number) for name, number in count.items()
        )
        failed = sum(tool.status == "error" for tool in tools)
        state = "done" if all(tool.status in {"done", "error"} for tool in tools) else "running"
        title = row_title(state, said, "")
        self.update(title + Content.styled(f" · {t('tool.group.failed', count=failed)}", RED) if failed else title)

    def on_click(self) -> None:
        self.show(not self.open)

    def copy_text(self) -> str:
        return "\n\n".join(member.copy_text() for member in self.members)


class Transcript(VerticalScroll):
    # A click takes the entry it is on. The focus alone would go to the last one and move the view there.
    FOCUS_ON_CLICK = False
    BINDINGS: ClassVar = [
        Binding("up", "choose(-1)", show=False),
        Binding("down", "choose(1)", show=False),
        Binding("shift+left", "choose_message(-1)", show=False),
        Binding("shift+right", "choose_message(1)", show=False),
        Binding("left", "fold(True)", show=False),
        Binding("right", "fold(False)", show=False),
        Binding("enter,ctrl+f", "view", show=False),
        Binding("ctrl+y", "copy_entry", show=False),
    ]

    class Typed(Message):
        """A key that belongs to the message box."""

        def __init__(self, text: str) -> None:
            super().__init__()
            self.text = text

    class Copied(Message):
        def __init__(self, text: str) -> None:
            super().__init__()
            self.text = text

    class Viewed(Message):
        """An entry to show on the whole screen."""

        def __init__(self, entry: Widget) -> None:
            super().__init__()
            self.entry = entry

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._chosen: Widget | None = None
        self._passed: UserBlock | None = None

    class Passed(Message):
        """Another message of the person is now the last one above the view, or none is."""

        def __init__(self, message: UserBlock | None) -> None:
            super().__init__()
            self.message = message

    # scrolling --------------------------------------------------------

    def on_mount(self) -> None:
        # Following the output moves the view without telling the watchers of scroll_y.
        self.screen.screen_layout_refresh_signal.subscribe(self, lambda _screen: self._look_above())

    def watch_scroll_y(self, old_value: float, new_value: float) -> None:
        super().watch_scroll_y(old_value, new_value)
        self._look_above()

    def _look_above(self) -> None:
        above = None
        for block in reversed(self.children):
            if isinstance(block, UserBlock) and block.virtual_region.y < self.scroll_y:
                # Its last row is empty, so the message is out of sight one row earlier.
                above = block if block.virtual_region.bottom - 1 <= self.scroll_y else None
                break
        if above is not self._passed:
            self._passed = above
            self.post_message(self.Passed(above))

    def bring_to_top(self, widget: Widget) -> None:
        self.release_anchor()
        self.scroll_to_widget(widget, top=True, animate=False)

    # choosing ---------------------------------------------------------

    def entries(self) -> list[Widget]:
        kinds = (UserBlock, AssistantBlock, SystemBlock, Collapsible, GroupRow)
        return [child for child in self.children if child.display and isinstance(child, kinds)]

    def on_focus(self) -> None:
        entries = self.entries()
        if entries and not (self._chosen in entries and self._chosen.has_class("chosen")):  # a click chose already
            self._choose(self._chosen if self._chosen in entries else entries[-1])

    def on_blur(self) -> None:
        if self._chosen is not None:
            self._chosen.remove_class("chosen")

    def on_click(self, event: Click) -> None:
        if event.widget is not None and not self.screen.get_selected_text():
            self._take(event.widget)

    def on_card_clicked(self, event: Card.Clicked) -> None:
        self._take(event.card)

    def _take(self, clicked: Widget) -> None:
        """Choose the entry that was clicked, and leave the view where it is."""
        entry = next((item for item in clicked.ancestors_with_self if item.parent is self), None)
        if entry not in self.entries():
            return
        if self._chosen is not None:
            self._chosen.remove_class("chosen")
        self._chosen = entry
        entry.add_class("chosen")
        if not self.has_focus:
            self.focus(scroll_visible=False)

    def _choose(self, entry: Widget) -> None:
        if self._chosen is not None:
            self._chosen.remove_class("chosen")
        self._chosen = entry
        entry.add_class("chosen")
        self.release_anchor()  # it would pull the view back to the newest output
        self.scroll_to_widget(entry, animate=False)

    def action_choose(self, step: int) -> None:
        entries = self.entries()
        if not entries:
            return
        at = entries.index(self._chosen) if self._chosen in entries else len(entries)
        if step > 0 and at >= len(entries) - 1:
            self.anchor()  # below the last entry: follow what comes
            return
        self._choose(entries[max(0, at + step)])

    def action_choose_message(self, step: int) -> None:
        entries = self.entries()
        at = entries.index(self._chosen) if self._chosen in entries else len(entries)
        ahead = reversed(entries[:at]) if step < 0 else iter(entries[at + 1:])
        if (found := next((entry for entry in ahead if isinstance(entry, UserBlock)), None)) is not None:
            self._choose(found)

    def action_fold(self, close: bool | None = None) -> None:
        """Close or open the chosen entry; without a wish, the other of the two."""
        entry = self._chosen
        if isinstance(entry, GroupRow):
            entry.show(not entry.open if close is None else not close)
        elif isinstance(entry, Collapsible):
            group = getattr(entry, "group", None)
            if close and entry.collapsed and group is not None:  # closed already, so close what it is in
                group.show(False)
                self._choose(group)
                return
            fold_in_place(entry, not entry.collapsed if close is None else close)
        elif isinstance(entry, UserBlock):
            entry.fold(close)

    def action_view(self) -> None:
        """Show all of the chosen entry. A row that stands for several calls opens to them instead."""
        if isinstance(self._chosen, GroupRow):
            self.action_fold()
        elif self._chosen is not None:
            self.post_message(self.Viewed(self._chosen))

    def action_copy_entry(self) -> None:
        text = self._chosen.copy_text() if self._chosen is not None else ""
        if text.strip():
            self.post_message(self.Copied(text))

    def on_key(self, event: Key) -> None:
        if event.is_printable and event.character:
            event.prevent_default()
            event.stop()
            self.post_message(self.Typed("" if event.character == " " else event.character))

    # groups -----------------------------------------------------------

    def regroup(self, *, newest: bool = False) -> None:
        """Fold calls in a row that only look. ``newest`` checks just the last of them."""
        blocks = list(self.children)
        if newest:
            start = len(blocks)
            while start and _may_fold(blocks[start - 1]):
                start -= 1
            blocks = blocks[start:]
        group: GroupRow | None = None
        members: list[ToolBlock] = []
        between: list[Widget] = []
        waiting: list[Widget] = []
        for block in [*blocks, None]:
            if isinstance(block, GroupRow):
                group = block
            elif isinstance(block, ToolBlock) and _may_fold(block):
                members.append(block)
                between += waiting
                waiting = []
            elif block is not None and _may_fold(block):  # a thought: folded when another call follows it
                waiting += [block] if members else []
            else:
                if len(members) >= _SMALLEST_GROUP:
                    if group is None:
                        self.mount(group := GroupRow(), before=members[0])
                    group.hold(members, between)
                group, members, between, waiting = None, [], [], []

    def show_all(self) -> None:
        """Open or close every card. One that is closed is enough to open them all."""
        groups = list(self.query(GroupRow))
        cards = [
            card for card in self.query("ToolBlock, SubagentBlock").results(Collapsible)
            if card.display or getattr(card, "group", None) is not None
        ]
        close = not any(card.collapsed for card in cards) and all(group.open for group in groups)
        for group in groups:
            group.show(not close)
        for card in cards:
            fold_in_place(card, close)


def _may_fold(block: Widget) -> bool:
    if isinstance(block, ToolBlock):
        return block.tool.name in _LOOKS
    return isinstance(block, GroupRow) or (isinstance(block, ReasoningBlock) and block.ended)


__all__ = ["Asked", "GroupRow", "Transcript"]

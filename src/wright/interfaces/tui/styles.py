"""Fullscreen layout applied by WrightTUI."""

from rich.terminal_theme import TerminalTheme

# What "red" or "cyan" in a text means here. Textual's own set has one shrill pink for both red and magenta.
_COLORS = [
    (25, 31, 39), (228, 122, 122), (148, 201, 160), (215, 187, 130),
    (131, 169, 212), (191, 168, 230), (120, 196, 208), (220, 227, 235),
]
ANSI_COLORS = TerminalTheme((20, 24, 29), (220, 227, 235), _COLORS, [(100, 114, 130), *_COLORS[1:]])

APP_CSS = """
Screen {
    background: #14181d;
    color: #dce3eb;
    overflow: hidden;  /* a tall dialog covers the conversation, it does not make the window scroll */
}

#status {
    dock: top;
    height: 3;
    background: #191f27;
    color: #9aa9ba;
    padding: 1 2;
}

#brand {
    width: auto;
    color: #a9c7ee;
    text-style: bold;
}

#status-model {
    width: auto;
    padding: 0 1;
    color: #bfa8e6;
}

#status-workspace {
    width: auto;
    padding: 0 1;
    color: #8da4be;
}

#status-state {
    width: auto;
    padding: 0 1;
    color: #94b9ae;
}

#status-state.running {
    color: #d7bb82;
    text-style: bold;
}

#status-meta {
    width: 1fr;
    color: #9aa9ba;
    text-align: right;
}

#context {
    width: auto;
    padding-left: 2;
    color: #94c9b2;
}

#context.warning {
    color: #c4a35a;
}

#transcript {
    height: 1fr;
    padding: 1 3;
    scrollbar-size: 1 1;
    scrollbar-background: #14181d;
    scrollbar-color: #354456;
    scrollbar-color-hover: #6682a1;
}

#composer-wrap {
    dock: bottom;
    height: auto;
    background: #14181d;
    padding: 0 2 1 2;
}

#activity {
    height: 1;
    padding: 0 2;
    color: #d7bb82;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

#attachments {
    display: none;
    height: auto;
    margin: 0 1;
    padding: 0 1;
    color: #b9c8d8;
    background: #202a35;
    border-left: solid #52718f;
}

#composer {
    height: 5;
    min-height: 5;
    max-height: 8;
    background: #191f27;
    border: round #354456;
    padding: 0 1;
}

#composer:focus {
    border: round #83a9d4;
}

#composer-hint {
    height: 1;
    padding: 0 2;
    color: #8091a5;
}

#slash-suggestions {
    display: none;
    height: auto;
    max-height: 11;
    margin: 0 1;
    padding: 0 1;
    background: #202a35;
    border: round #52718f;
    color: #b9c8d8;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

/* One empty line between blocks: margins that meet count once. */
.msg {
    height: auto;
    margin: 1 0;
    padding: 0 0 0 1;
}

.user {
    color: #c3d8f2;
    background: #1c2734;
    border-left: thick #83a9d4;
    padding: 1 2;
}

.assistant {
    color: #dce3eb;
    border-left: solid #527767;
    padding: 0 2;
}

.assistant.draft {
    color: #bdcbdc;
    border-left: solid #6682a1;
}

.reasoning {
    height: auto;
    margin: 1 0 1 1;
    color: #a4afc2;
    background: #191f27;
    border: none;
    border-left: solid #696b88;
    padding: 0;
}

.reasoning-body {
    color: #a4afc2;
    padding: 0 1 1 1;
}

.welcome {
    height: auto;
    color: #94a2b3;
    margin: 1 0;
}

.system {
    color: #94a2b3;
    border-left: solid #354456;
    text-style: italic;
}

.system.failed {
    color: #e88388;
    border-left: solid #e88388;
    text-style: none;
}

.usage {
    height: auto;
    margin: 1 0 1 2;
    color: #8999ad;
}

.usage:hover {
    color: #dce3eb;
}

.tool {
    height: auto;
    margin: 1 0 1 1;
    background: #191f27;
    border: none;
    border-left: solid #354456;
    padding: 0;
}

/* Closed cards are one line each, and follow each other without a gap. */
.tool.-collapsed, .reasoning.-collapsed {
    margin: 0 0 0 1;
}

.tool.running {
    color: #d7bb82;
}

.tool.done {
    color: #94c9b2;
}

.tool.error {
    color: #e49b9b;
}

.tool-body {
    color: #b0bdcc;
    padding: 0 1 1 1;
}

ModalScreen {
    align: center bottom;
    background: transparent;
}

#dialog {
    width: 100%;
    margin: 0 2;
    height: auto;
    max-height: 90%;
    background: #191f27;
    border: round #83a9d4;
    padding: 1 2;
}

.dialog-kicker {
    color: #8aa0b8;
    text-style: italic;
}

.dialog-title {
    text-style: bold;
    color: #f0f0f0;
    margin: 1 0;
}

.dialog-subject {
    color: #c8c8c8;
    margin-bottom: 1;
}

.dialog-meta {
    color: #c4a35a;
}

.dialog-reason {
    color: #9a9a9a;
    margin: 1 0;
}

/* PermissionModal sizes the details and the answers to the window. */
#dialog.permission {
    padding: 0 2;
    max-height: 100%;
}

.permission .dialog-title {
    margin: 0 0 1 0;
}

.dialog-details {
    height: auto;
    color: #c8c8c8;
}

/* Leaves room for the title and the three answers in a small window. */
.rewind-files {
    max-height: 40vh;
}

.dialog-choices {
    height: auto;
    margin-top: 1;
}

.dialog-choice-detail {
    height: auto;
    max-height: 3;
    padding: 0 1;
    color: #9a9a9a;
}

.dialog-hint {
    color: #8091a5;
}

ChoiceButton {
    width: 100%;
    height: 1;
    background: #191f27;
    color: #b9c8d8;
    text-align: left;
    content-align: left middle;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

ChoiceButton:focus {
    background: #2b4059;
    color: #f0f0f0;
    text-style: bold;
}

ChoiceButton.deny {
    color: #e49b9b;
}

#dialog Input {
    height: 3;
    background: #191f27;
    color: #dce3eb;
    border: round #354456;
    padding: 0 1;
}

#dialog Input:focus {
    border: round #83a9d4;
}

.dialog-options {
    height: auto;
    max-height: 60%;
    margin: 1 0;
}

#history-list {
    height: auto;
    max-height: 12;
    margin: 1 0;
    padding: 0;
    border: none;
    background: #191f27;
    color: #b9c8d8;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

#history-list > .option-list--option-highlighted {
    background: #2b4059;
    color: #f0f0f0;
}

#history-preview {
    max-height: 8;
    color: #8fa3b8;
}

Tooltip {
    background: #253241;
    color: #e0e8f2;
    border: round #6682a1;
    padding: 1 2;
    max-width: 60;
}

CollapsibleTitle {
    max-width: 100%;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}
"""

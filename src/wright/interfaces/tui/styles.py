"""Fullscreen layout applied by WrightTUI."""

from rich.terminal_theme import TerminalTheme

# The palette of Grok Build's GrokNight theme (Apache License 2.0): neutral grays with TokyoNight accents.
# What "red" or "cyan" in a text means here. Textual's own set has one shrill pink for both red and magenta.
_COLORS = [
    (28, 28, 28), (247, 118, 142), (158, 206, 106), (224, 175, 104),
    (122, 162, 247), (187, 154, 247), (125, 207, 255), (225, 225, 225),
]
ANSI_COLORS = TerminalTheme((20, 20, 20), (225, 225, 225), _COLORS, [(108, 108, 108), *_COLORS[1:]])

GREEN, RED, YELLOW, VIOLET, GOLD = "#9ece6a", "#f7768e", "#e0af68", "#bb9af7", "#ffdb8d"
TEXT, SOFT, GRAY, DIM = "#e1e1e1", "#c8c8c8", "#787878", "#585858"

APP_CSS = """
Screen {
    background: #141414;
    color: #e1e1e1;
    overflow: hidden;  /* a tall dialog covers the conversation, it does not make the window scroll */
}

#status {
    dock: top;
    height: 2;
    padding: 1 2 0 2;
    color: #787878;
}

#branch {
    width: auto;
    max-width: 40%;
    padding-right: 1;
    color: #c8c8c8;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

#workspace {
    width: auto;
    max-width: 50%;
    color: #787878;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

#status-meta {
    width: 1fr;
    text-align: right;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

#context {
    width: auto;
    padding-left: 2;
    color: #e1e1e1;
}

#context.warning {
    color: #e0af68;
}

#conversation {
    height: 1fr;
    layers: output pinned;
}

/* Lies in the empty row over the output, inset like the messages. */
#asked {
    layer: pinned;
    dock: top;
    height: 1;
    margin: 0 3 0 2;
    padding: 0 2;
    background: #242424;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

#asked:hover {
    background: #2c2c2c;
}

#plan {
    height: auto;
    padding: 0 1 1 2;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

#transcript {
    layer: output;
    height: 1fr;
    padding: 1 2;
    scrollbar-size: 1 1;
    scrollbar-background: #111111;
    scrollbar-color: #242424;
    scrollbar-color-hover: #505058;
}

#composer-wrap {
    dock: bottom;
    height: auto;
    background: #141414;
    padding: 0 2 1 2;
}

#activity {
    height: 2;
    padding: 0 0 1 0;
}

#doing {
    width: 1fr;
    color: #bb9af7;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

#turn-time {
    width: auto;
    color: #787878;
}

#stop {
    display: none;
    width: auto;
    padding-left: 1;
    color: #787878;
}

#stop:hover {
    color: #f7768e;
}

#attachments {
    display: none;
    height: auto;
    margin: 0 1;
    padding: 0 1;
    color: #c8c8c8;
    background: #1c1c1c;
    border-left: solid #505058;
}

#composer-box {
    height: auto;
    border: round #323237;
    border-title-align: right;
    border-title-color: #787878;
    border-subtitle-align: right;
    border-subtitle-color: #787878;
    padding: 0 1;
}

#composer-box:focus-within {
    border: round #505058;
}

/* Plan mode only looks: the box says so. */
#composer-box.plan {
    border: round #ffdb8d;
}

#prompt-mark {
    width: 2;
    color: #c8c8c8;
}

#prompt-mark.command {
    color: #e0af68;
}

#composer, #composer:focus {
    width: 1fr;
    height: 1;
    max-height: 8;
    background: transparent;
    border: none;
    padding: 0;
}

#composer .text-area--cursor-line {
    background: transparent;
}

#composer-hint {
    height: 2;
    padding: 1 0 0 0;
    color: #787878;
}

#slash-suggestions {
    display: none;
    height: auto;
    max-height: 11;
    margin: 0;
    padding: 0 1;
    background: #1c1c1c;
    border: round #505058;
    color: #c8c8c8;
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
    color: #e1e1e1;
    background: #242424;
    padding: 1 2;
}

.assistant, .assistant.draft {
    color: #e1e1e1;
    padding: 0 2;
}

.reasoning {
    height: auto;
    margin: 1 0;
    background: transparent;
    border: none;
    padding: 0;
}

.reasoning-body {
    color: #787878;
    margin: 0 0 0 2;
    padding: 0 1 0 1;
    border-left: solid #414141;
}

.welcome {
    width: 100%;
    height: auto;
    align-horizontal: center;
}

/* Until the first message, the page stands in the middle. */
#transcript.empty {
    align-vertical: middle;
}

#welcome-box {
    width: auto;
    max-width: 100%;
    height: auto;
    border: round #323237;
    padding: 1 2;
}

#welcome-logo {
    width: auto;
    padding: 1 4 0 1;
    color: #bb9af7;
}

#welcome-menu {
    width: 52;
    max-width: 100%;
    height: auto;
}

.welcome-head {
    margin-bottom: 1;
    color: #787878;
}

WelcomeRow {
    width: 100%;
    height: 1;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

WelcomeRow:hover {
    background: #242424;
}

WelcomeRow.first-key {
    margin-top: 1;
}

.system {
    color: #787878;
    padding: 0 2;
}

.system.failed {
    color: #f7768e;
}

.usage {
    height: auto;
    margin: 1 0 1 2;
    color: #787878;
}

.usage:hover {
    color: #e1e1e1;
}

.tool {
    height: auto;
    margin: 1 0;
    background: transparent;
    border: none;
    padding: 0;
}

/* Closed cards are one line each, and follow each other without a gap. */
.tool.-collapsed, .reasoning.-collapsed {
    margin: 0;
}

Collapsible Contents {
    padding: 0;
}

.group {
    height: 1;
    padding: 0 2;
    color: #c8c8c8;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

.group:hover {
    background: #2c2c2c;
}

.member {
    margin-left: 2;
}

.tool.member.-collapsed, .reasoning.member.-collapsed {
    margin: 0 0 0 2;
}

/* The entry the arrow keys are at. Column 0 is free in all of them. */
.chosen {
    background: #242424;
    outline-left: thick #7aa2f7;
}

.tool-body {
    color: #c8c8c8;
    margin: 0 0 0 2;
    padding: 0 1;
    border-left: solid #414141;
}

.tool.error .tool-body {
    border-left: solid #f7768e;
}

.tool.running .tool-body, .tool.awaiting .tool-body {
    border-left: solid #bb9af7;
}

#viewer {
    width: 100%;
    height: 100%;
    background: #141414;
    padding: 1 2;
}

#viewer-title {
    height: 2;
    padding: 0 1;
    border-bottom: solid #323237;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

#viewer-body {
    height: 1fr;
    padding: 1 1 0 1;
    scrollbar-size: 1 1;
    scrollbar-background: #111111;
    scrollbar-color: #242424;
    scrollbar-color-hover: #505058;
}

#viewer-text {
    height: auto;
    color: #e1e1e1;
}

#viewer-search {
    height: 3;
    background: #1c1c1c;
    color: #e1e1e1;
    border: round #323237;
    padding: 0 1;
}

#viewer-hint {
    height: 2;
    padding: 1 0 0 0;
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
    background: #1c1c1c;
    border: round #505058;
    padding: 1 2;
}

.dialog-kicker {
    color: #787878;
}

.dialog-title {
    text-style: bold;
    color: #e1e1e1;
    margin: 1 0;
}

.dialog-subject {
    color: #c8c8c8;
    margin-bottom: 1;
}

.dialog-meta {
    color: #e0af68;
}

.dialog-reason {
    color: #787878;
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
    color: #787878;
}

.dialog-hint {
    color: #787878;
}

ChoiceButton {
    width: 100%;
    height: 1;
    background: #1c1c1c;
    color: #c8c8c8;
    text-align: left;
    content-align: left middle;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

ChoiceButton:focus {
    background: #363636;
    color: #e1e1e1;
    text-style: bold;
}

ChoiceButton.deny {
    color: #f7768e;
}

#dialog Input {
    height: 3;
    background: #1c1c1c;
    color: #e1e1e1;
    border: round #323237;
    padding: 0 1;
}

#dialog Input:focus {
    border: round #505058;
}

.dialog-options {
    height: auto;
    max-height: 60%;
    margin: 1 0;
}

#search-list {
    height: auto;
    max-height: 12;
    margin: 1 0;
    padding: 0;
    border: none;
    background: #1c1c1c;
    color: #c8c8c8;
    text-wrap: nowrap;
    text-overflow: ellipsis;
    scrollbar-size: 1 1;
    scrollbar-background: #1c1c1c;
    scrollbar-color: #323237;
    scrollbar-color-hover: #505058;
}

#search-list > .option-list--option-highlighted {
    background: #363636;
    color: #e1e1e1;
}

#search-preview {
    max-height: 8;
    color: #787878;
}

Tooltip {
    background: #242424;
    color: #e1e1e1;
    border: round #505058;
    padding: 1 2;
    max-width: 60;
}

CollapsibleTitle, CollapsibleTitle:focus {
    max-width: 100%;
    color: #c8c8c8;
    background: transparent;
    text-style: none;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

CollapsibleTitle:hover, CollapsibleTitle:focus {
    background: #2c2c2c;
}

ChoiceButton:focus {
    color: #e1e1e1;
}
"""

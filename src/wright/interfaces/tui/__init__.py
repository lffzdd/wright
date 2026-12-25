"""Fullscreen TUI host (opt-in via ``wright --ui tui``).

Nothing is imported here: ``terminal.configure_terminal`` has to run before
Textual is loaded, because Textual reads its environment variables on import.
"""

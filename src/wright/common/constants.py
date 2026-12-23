"""Common system-wide constants and defaults."""

from __future__ import annotations

APP_NAME = "wright"
APP_VERSION = "0.1.0"

# LLM defaults
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_CONTEXT_LIMIT = 128_000
DEFAULT_TEMPERATURE = 0.0

# Performance & Token estimation
CHARS_PER_TOKEN = 4
# Rough estimates count UTF-8 bytes, so CJK text (3 bytes a character) is not
# undercounted the way characters are; each message also carries role and
# framing tokens.
BYTES_PER_TOKEN = 4
MESSAGE_OVERHEAD_TOKENS = 3
DEFAULT_TIMEOUT = 60.0
DEFAULT_POLL_INTERVAL = 0.5

# Seconds a model may keep one shell call or one wait open. Longer work belongs in the background.
MAX_TOOL_WAIT_SECONDS = 600

# Step limits
DEFAULT_MAX_STEPS = 50
MAX_TOOL_CALLS_PER_TURN = 20

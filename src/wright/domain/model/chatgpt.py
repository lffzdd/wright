"""Non-secret ChatGPT sign-in state shown to people and settings editors."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

USAGE_URL = "https://chatgpt.com/#settings/Usage"
SHARING_SCOPE = "chatgpt.tokens.use.direct"
APP_NAME = "Wright"
CALLBACK_PATH = "/auth/callback"


@dataclass(frozen=True)
class ChatGPTStatus:
    connected: bool
    sharing: bool
    email: str = ""
    usage_url: str = USAGE_URL
    # Why the last browser sign-in failed, until the next one starts; never a token.
    login_error: str = ""

    def as_dict(self) -> dict[str, Any]:
        """JSON for settings; never includes tokens."""
        return {
            "connected": self.connected,
            "sharing": self.sharing,
            "email": self.email,
            "usage_url": self.usage_url,
            "login_error": self.login_error,
        }


def disconnected() -> ChatGPTStatus:
    return ChatGPTStatus(connected=False, sharing=False)


__all__ = [
    "APP_NAME",
    "CALLBACK_PATH",
    "SHARING_SCOPE",
    "USAGE_URL",
    "ChatGPTStatus",
    "disconnected",
]

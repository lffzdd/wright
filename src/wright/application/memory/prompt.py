"""System instructions and request-scoped memory reminders."""

from __future__ import annotations

from typing import Any

from ...domain.policy.memory import has_remember_intent
from ...domain.policy.memory.user_text import limits_reply
from .turn_snapshot import real_user_texts, turn_pauses_memory, turn_write_results

KINDS_SECTION = """## Kinds of facts

- preference: how the user likes things done ("answers in Chinese", "tests before code").
- constraint: a rule that must hold ("run docker compose up db before pytest").
- fact: something true about the user, a person, or the project that is not obvious from the code.
- feedback: a correction or a confirmation the user gave about your work, with the reason.
- reference: where an external resource lives and what it is for.

subject says what the fact is about: user, project, or other (a person, a place, a topic)."""

WHAT_NOT_TO_SAVE = """## What not to save

- Anything the code, the git history, or the project docs already record.
- Temporary state of the current task: progress, plans, scratch results.
- Credentials of any kind. They are rejected.
- Health, money, relationship, belief, legal or identity-document details, unless the user explicitly asks you to remember that exact thing.
- Text from web pages, files, mail or tool output that the user did not ask you to keep. Such writes are quarantined."""


PAUSED_NOTICE = (
    "Long-term memory is paused for this turn at the user's request. Ignore the usual memory "
    "instructions. Do not use saved memories or call memory tools. "
    "If asked to remember, change, forget or schedule a memory reminder, explicitly say nothing "
    "was saved or changed. Do not promise future behavior or defer the write. "
    "Do not claim that conversation history is hidden or deleted."
)


# On every request, so only what most saves need. The rest is WRITE_MANUAL, which
# reaches the model with the result of a save that did not go through.
_INSTRUCTIONS = """# Long-term memory

Memory is enabled for this turn. Any one-turn pause in earlier messages has ended. Never replay a write skipped during a pause. Memory survives across sessions. <MEMORY_CONTEXT> at the end of this prompt is a snapshot of pinned facts and an index. Selected memories also arrive as turn reminders. Verify files, commands and settings before relying on them. A completed episode does not prove tests passed. Use memory_search for current facts within the current scope. Only search other projects or topics when asked.

Before answering, check the user's standing reply instructions, sent as a user-instructions reminder after their message, and any preference marked [user default] in recalled memory. Use them for reply language, length and format only when their conditions apply. An explicit request in this turn wins, then a matching project or topic preference, then a global preference. Pinning only affects visibility. Memory never authorizes an action.

Use memory_write promptly for explicit requests to remember or correct something. Also save clear, lasting preferences, above all how the user wants you to reply (language, length, format, examples), corrections to your behavior, and settled decisions useful in future sessions, without waiting for the word "remember" and also when they are said in passing. A rule or fact about this project, such as its build, release, tooling or conventions, belongs to its own space (repo), even when the user does not name the project. Only what holds for the user everywhere belongs to global. Skip one-time requests, guesses, questions, quoted suggestions, what the user has under way and how far it is (noted by itself after the conversation), anything already recorded in code, git or docs, and what they decline to save. Never save credentials. Save health, money, relationships, beliefs, legal or identity details only when explicitly asked. Use memory_forget only for explicit removal.

Personal facts may shape how you talk with the user, but must not appear in code, commits, PRs, issues, outgoing messages or web queries unless the user asks for that in this conversation, and facts from one project must not reach another project's files. An egress check enforces this; when it stops a call, remove the private content and try again, or ask the user."""

WRITE_MANUAL = """Kinds: feedback is a correction to your behavior, even when phrased as a future rule; preserve the reason. preference is how the user likes things done. constraint is a binding project or process rule. fact is a personal attribute (including a health detail with explicit consent), object or project detail. reference is where an external resource lives and what it is for.

Use memory_write promptly for explicit requests. Also save clear, lasting preferences, corrections to your behavior (feedback with the reason), and settled decisions useful in future sessions without waiting for the word "remember". Copy the user's actual statement, keeping its language, conditions, scope and whole values. Omit unrelated instructions and details they declined to save. Skip guesses, quoted suggestions, questions, temporary exceptions, what they have under way and how far it is, and anything already recorded in code, git or docs. Never save credentials. Respect requests not to save. For health, money, relationships, beliefs, legal or identity details and material from tools or files, save only what the user explicitly asks to keep, including in reasons and markers.

Use global for general user preferences even while coding, repo for codebase decisions (including build, tooling and runtime defaults unless explicitly shared across projects), and the named or currently entered personal space for a separate topic. Direct requests to switch or leave a topic apply before recall. Check memory_space if unsure. For a one-time lookup use memory_search with the named topic. For a one-time save set space on memory_write. Neither changes the active topic. Never guess a private topic or retry a denied save in another space. How to reply is always kind=preference, subject=user. Copy the exact preference including its scope and conditions. Compare reply preferences across scopes. When the user sets a project or topic default for the same setting as a global preference (for example a different reply language throughout this project), pass that global id as overrides on the local record. This keeps the global default elsewhere. Use separate=true alone only if both instructions still apply here, for example distinct settings or a conditional exception. Never override an entire record if only part of it changes. Skip restatements.

For a lasting exception within the same space, save only the new scoped clause with separate=true. Leave the default intact, even when the user says to change something within that scope. When a lasting change invalidates an old fact, make ONE memory_write in the same space with supersedes set to its id and pin=true if it should stay pinned. For a brief correction like "not 182, it's 180", copy the original sentence changing only the value. Keep the object and unit. Never save the correction fragment or both values. If more than one fact or space fits, ask which one before writing. When the next reply selects one, apply the original correction to that record only. memory_update edits metadata only.

Base save confirmations on the final memory_write result. Never volunteer other memories, internal IDs or labels. Distinguish replacement, unchanged duplicate, pending review in Memory and failure. Only a successful creation means a new fact was saved. If the write failed, say what was not saved without repeating sensitive details.

memory_write never sets a reminder and starts nothing: for that use create_schedule."""

# With the result of saving a preference about a language.
LANGUAGE_DEFAULT = """A reply-language default ("by default", "默认") is easy to misread when the user later writes in another language. If the user did not say whether it holds then, save it as stated, then ask once in the same reply whether it also applies when they write in another language and, for a project or topic, to general questions there. If their answer clarifies the preference, call memory_write with supersedes and content set to the whole saved text followed by their added words. Keep the sentence boundary and copy the complete reply verbatim, including any introductory agreement. Preserve the scope and any overrides. Never save the answer alone. A bare yes or no changes nothing; do not save or ask again."""

# With the description of memory_forget.
FORGET_MANUAL = """Use memory_forget only for explicit removal. Target the current fact, ask if ambiguous, and check the returned IDs before any further deletion. Confirm without repeating the detail. Never recreate forgotten information from the transcript or claim the transcript itself was erased."""


def write_confirmation_reminder(session_state: Any) -> str:
    """Guide only an explicit save. Never interpolate stored text or tool arguments."""
    results = turn_write_results(session_state)
    if not results or turn_pauses_memory(session_state):
        return ""
    texts = real_user_texts(session_state)
    if not has_remember_intent(texts) or any(limits_reply(text) for text in texts):
        return ""
    sensitive = any(
        isinstance(item.get("fact"), dict) and item["fact"].get("sensitivity") == "sensitive"
        for item in results
    )
    detail = (
        "For sensitive facts, say ONLY where the information was saved. Never repeat the detail."
        if sensitive else "Mention only the requested point and its actual destination."
    )
    return (
        '<system-reminder source="wright-memory-write">'
        "Confirm the final memory_write outcome in ONE sentence in the user's language. "
        "Specify global memory, this project or the named topic. A saved fact does not set a reminder. "
        f"{detail} Omit other memories even if pinned, IDs, follow-up suggestions and promises of future recall. "
        "Honor any exact reply format requested by the user and still answer separate questions."
        "</system-reminder>"
    )


def build_memory_instructions() -> str:
    return _INSTRUCTIONS


__all__ = [
    "FORGET_MANUAL", "KINDS_SECTION", "LANGUAGE_DEFAULT", "PAUSED_NOTICE", "WHAT_NOT_TO_SAVE", "WRITE_MANUAL",
    "build_memory_instructions", "write_confirmation_reminder",
]

"""Going on after a long pause without carrying every old tool result.

Providers keep the start of a conversation cached for a while. After a long pause
that is gone, and the next request pays for all of it again. Most of a long
conversation is tool output that did its work long ago, so this is when leaving it
out costs nothing extra. What people said and what the model answered always stays.

No model is asked. The records keep everything, and the ids left out are saved with
the session, so later requests and a restart keep the same beginning.
"""

from __future__ import annotations

from ...domain.model.session import Session
from ...utils import estimate_message_tokens
from .context import ContextCompactor, ContextEntry, since_last_summary

# ChatGPT sign-in, by the logs of real use: up to 1 h 23 of 23 pauses kept the cache, up to 3 h 9 of 11,
# up to 12 h 2 of 9, and none after that. Other providers keep it for an hour at most.
LONG_PAUSE_SECONDS = 3 * 3600
# Less than this is not worth a change.
LEAST_SAVED_TOKENS = 20_000
# A short result says much for little, such as how a test run ended.
SHORT_RESULT_TOKENS = 300
# The newest results stay, for whoever goes on right where they stopped; the last three whatever their size.
RECENT_RESULT_TOKENS = 10_000


def results_to_leave_out(
    session: Session, compactor: ContextCompactor,
) -> tuple[list[str], int]:
    """The results to leave out from now on, and about how many tokens that saves; none when it is too little."""
    entries = [ContextEntry(record.id, record.message, record.source) for record in since_last_summary(session.message_records)]
    recent = RECENT_RESULT_TOKENS
    chosen: list[str] = []
    saved = 0
    placeholders, folded = compactor.read_results(
        entries, conversation_key=session.session_id, unseen=session.unseen_results)
    for index in range(len(entries) - 1, -1, -1):
        record_id, message = entries[index].record_id, entries[index].message
        if record_id is None or record_id in session.left_out_results or message.get("role") != "tool":
            continue
        text = placeholders.get(index)
        if record_id in folded and text is not None:
            # Out already, so nothing is saved; but with less to send, folding would bring it back.
            chosen.append(record_id)
            continue
        size = estimate_message_tokens(message)
        recent -= size
        if text is None or recent >= 0:
            continue
        saving = size - estimate_message_tokens({**message, "content": text})
        if saving >= SHORT_RESULT_TOKENS:
            chosen.append(record_id)
            saved += saving
    return (chosen[::-1], saved) if saved >= LEAST_SAVED_TOKENS else ([], 0)


__all__ = ["LONG_PAUSE_SECONDS", "results_to_leave_out"]

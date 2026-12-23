"""The provider says the request is too long although Wright thought it fits."""

import json
import re
import threading
import time

import pytest

from tests.fake_model_server import PROTOCOLS, FakeModelServer, answer, failure
from tests.test_model_failures import Turn, client
from wright.application.agent.compaction import (
    SUMMARY_SYSTEM,
    render_transcript,
    summarize,
)
from wright.domain.model.llm.events import ContentDone
from wright.domain.model.llm.model_errors import is_context_full, reported_context_limit
from wright.domain.model.session import COMPACT_SUMMARY_SOURCE

REFUSED = "prompt is too long: 60000 tokens > 40000 maximum"


def is_summary(request) -> bool:
    return SUMMARY_SYSTEM[:40] in json.dumps(request)


def turn(tmp_path, llm, **options):
    made = Turn(tmp_path, llm)
    made.agent._model_turn.summary_at = options.get("summary_at", 0.9)
    return made


def add_history(session, *, results: int = 6, size: int = 24_000):
    """Earlier work: a question, then tool results with their calls."""
    session.append_user_message("FIRST-QUESTION")
    for index in range(results):
        call = {"id": f"c{index}", "type": "function", "function": {"name": "read", "arguments": "{}"}}
        session.append_message({"role": "assistant", "content": "", "tool_calls": [call]})
        body = json.dumps({"ok": True, "err": "", "data": f"RESULT-{index} " + "word " * (size // 5)})
        session.append_message({"role": "tool", "tool_call_id": f"c{index}", "content": body})
    session.append_message({"role": "assistant", "content": "FIRST-ANSWER"})


class RefusingError(RuntimeError):
    def __init__(self, message, status=400, code=""):
        super().__init__(message)
        self.status_code = status
        self.body = {"error": {"message": message, "code": code or None}}


@pytest.mark.parametrize(("message", "limit"), [
    ("This model's maximum context length is 131072 tokens. However, you requested 140000 tokens.", 131_072),
    ("This model's maximum context length is 8,192 tokens, however you requested 9,000 tokens", 8_192),
    ("prompt is too long: 210000 tokens > 200000 maximum", 200_000),
    ("input length and `max_tokens` exceed context limit: 190000 + 20000 > 200000, decrease input length", 200_000),
    ("The input token count (1200000) exceeds the maximum number of tokens allowed (1048576).", 1_048_576),
    ("This model's maximum prompt length is 131072 but the request contains 537812 tokens.", 131_072),
    ("Prompt contains 40000 tokens, too large for model with 32768 maximum context length", 32_768),
    ("request (5000 tokens) exceeds the available context size (4096 tokens), try increasing it", 4_096),
    ("Range of input length should be [1, 129024]", 129_024),
    ("Your input exceeds the context window of this model. Please adjust your input and try again.", None),
    ("Please reduce the length of the messages or completion.", None),
])
def test_what_providers_say_about_a_request_that_is_too_long(message, limit):
    error = RefusingError(message)
    assert is_context_full(error)
    assert reported_context_limit(error) == limit


@pytest.mark.parametrize("error", [
    RefusingError("max_tokens is too large: 100000. This model supports at most 16384 completion tokens"),
    RefusingError("max_tokens: 64000 > 8192, which is the maximum allowed number of output tokens"),
    RefusingError("Request too large for gpt-x on tokens per min (TPM): Limit 30000, Requested 45000", 429),
    RefusingError("bad request"),
])
def test_other_refusals_are_not_taken_for_a_full_context(error):
    assert not is_context_full(error)


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_the_turn_goes_on_with_the_limit_the_provider_named(protocol, tmp_path):
    with FakeModelServer(protocol, [failure(400, REFUSED), answer("done")]) as server:
        llm = client(server)
        made = turn(tmp_path, llm)
        # Messages asks for a longer reply, which leaves less room for the history.
        add_history(made.session, size=16_000 if protocol == "messages" else 24_000)
        made.run()
    assert (made.answer, made.error) == ("done", "")
    assert llm.context_limit == 40_000
    # Folding old tool results was enough, so nothing was summarized.
    assert len(server.requests) == 2
    assert "FIRST-ANSWER" in json.dumps(server.requests[1])
    assert len(json.dumps(server.requests[1])) < len(json.dumps(server.requests[0]))
    assert "notice.context_overflow" in made.notices()


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_without_a_named_limit_the_conversation_is_summarized(protocol, tmp_path):
    steps = [failure(400, "Your input exceeds the context window of this model."), answer("THE-SUMMARY"), answer("done")]
    with FakeModelServer(protocol, steps) as server:
        llm = client(server)
        made = turn(tmp_path, llm)
        add_history(made.session)
        made.run()
    assert made.answer == "done"
    assert llm.context_limit == 100_000
    assert is_summary(server.requests[1])
    assert "THE-SUMMARY" in json.dumps(server.requests[2])
    assert "RESULT-0" not in json.dumps(server.requests[2])
    assert [r.source for r in made.session.message_records].count(COMPACT_SUMMARY_SOURCE) == 1


def test_a_request_still_refused_after_folding_is_summarized(tmp_path):
    steps = [failure(400, REFUSED), failure(400, REFUSED), answer("THE-SUMMARY"), answer("done")]
    with FakeModelServer("chat", steps) as server:
        made = turn(tmp_path, client(server))
        add_history(made.session)
        assert made.run().answer == "done"
    assert [is_summary(request) for request in server.requests] == [False, False, True, False]


def test_it_gives_up_with_the_providers_words_when_nothing_helps(tmp_path):
    def step(handler):
        summary = is_summary(handler.server.owner.requests[-1])
        (answer("THE-SUMMARY") if summary else failure(400, REFUSED))(handler)

    with FakeModelServer("chat", [step]) as server:
        made = turn(tmp_path, client(server))
        add_history(made.session)
        made.run()
    assert made.error == "error.context_full"
    assert "60000 tokens > 40000" in made.session.current_run().error
    assert len([request for request in server.requests if not is_summary(request)]) == 3


def test_a_first_message_that_is_too_long_is_not_sent_again(tmp_path):
    with FakeModelServer("chat", [failure(400, REFUSED)]) as server:
        made = turn(tmp_path, client(server)).run()
    assert made.error == "error.context_full"
    assert len(server.requests) == 1
    assert made.notices() == []


def test_compaction_switched_off_stays_off(tmp_path):
    with FakeModelServer("chat", [failure(400, REFUSED)]) as server:
        llm = client(server)
        made = turn(tmp_path, llm, summary_at=None)
        add_history(made.session)
        made.run()
    assert (made.error, len(server.requests), llm.context_limit) == ("error.context_full", 1, 100_000)


def test_a_window_smaller_than_wrights_own_instructions_is_not_summarized_for(tmp_path):
    with FakeModelServer("chat", [failure(400, "request (60000 tokens) exceeds the available context size (1024 tokens)")]) as server:
        made = turn(tmp_path, client(server))
        made.session.append_message({"role": "system", "content": "rule " * 3_000})
        add_history(made.session)
        made.run()
        assert made.error == "error.context_full"
        made.agent.run("again")
    assert not any(is_summary(request) for request in server.requests)


def test_a_number_smaller_than_what_the_model_already_took_is_not_believed(tmp_path):
    with FakeModelServer("chat", [failure(400, REFUSED), answer("THE-SUMMARY"), answer("done")]) as server:
        llm = client(server)
        made = turn(tmp_path, llm)
        add_history(made.session)
        made.session.context_history.append({"estimated": 50_000, "actual": 55_000})
        assert made.run().answer == "done"
    assert llm.context_limit == 100_000


def test_stop_works_while_the_summary_is_written(tmp_path):
    steps = [failure(400, "Your input exceeds the context window of this model."), answer("half", cut="hang")]
    with FakeModelServer("chat", steps) as server:
        made = turn(tmp_path, client(server, idle=60))
        add_history(made.session)

        def stop():
            deadline = time.monotonic() + 10
            while len(server.requests) < 2 and time.monotonic() < deadline:
                time.sleep(0.02)
            time.sleep(0.2)
            made.stop.set()

        threading.Thread(target=stop, daemon=True).start()
        started = time.monotonic()
        made.run()
        assert time.monotonic() - started < 5
    assert made.session.current_run_status() == "cancelled"
    assert len(server.requests) == 2
    assert not any(record.source == COMPACT_SUMMARY_SOURCE for record in made.session.message_records)


class SmallSummarizer:
    """Refuses anything longer than ``chars``."""

    def __init__(self, chars, limit=None):
        self.chars, self.context_limit, self.sent = chars, limit, []

    def __call__(self, messages, **_):
        text = messages[1]["content"]
        self.sent.append(text)
        if len(text) > self.chars:
            raise RefusingError("Your input exceeds the context window of this model.")
        yield ContentDone("short", finish_reason="stop")


def long_history():
    messages = [{"role": "user", "content": "THE-FIRST-REQUEST " + "a" * 9_000 + " END-OF-REQUEST"}]
    for index in range(200):
        messages.append({"role": "tool", "tool_call_id": f"c{index}", "content": f"RESULT-{index} " + "word " * 1_000})
    return [*messages, {"role": "assistant", "content": "THE-LAST-STEP"}]


def test_a_summary_request_that_is_too_long_is_shortened_and_sent_again():
    llm = SmallSummarizer(100_000)
    assert summarize(llm, long_history()) == "short"
    assert len(llm.sent) > 1
    assert "THE-FIRST-REQUEST" in llm.sent[-1] and "THE-LAST-STEP" in llm.sent[-1]


def test_the_summary_request_fits_the_summarizer_from_the_start():
    llm = SmallSummarizer(400_000, limit=32_000)
    summarize(llm, long_history())
    from wright.utils.token_counter import estimate_tokens

    assert len(llm.sent) == 1
    assert estimate_tokens(llm.sent[0]) < 32_000


def test_what_people_wrote_is_kept_whole_and_tool_results_give_way():
    text = render_transcript(long_history())
    assert "END-OF-REQUEST" in text and "a" * 9_000 in text
    shorter = render_transcript(long_history(), 60_000)
    assert len(shorter) <= 60_000
    assert "a" * 9_000 in shorter
    assert len(re.findall(r"RESULT-\d+", shorter)) > 20

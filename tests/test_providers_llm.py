"""The model client: schema check, one retry, the reply cache, token logging.

A fake stands in for the Anthropic SDK client; no test calls the model.
"""

from __future__ import annotations

import anthropic
import httpx2
import pytest
from sqlalchemy import select

from app import db, versions
from app.models import EventLog
from app.providers.http import DiskCache
from app.providers.llm import STAGE_EFFORT, STAGE_THINKING_ALLOWANCE, THINKING_ALLOWANCE, AnthropicLLM
from app.providers.types import LLM, LLMError
from helpers_providers import FakeAnthropic, model_message

KEY = "sk-ant-test-key-never-real"
MODEL = "claude-sonnet-5-5"

SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "maxLength": 12},
        "keys": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 3},
    },
    "required": ["title", "keys"],
    "additionalProperties": False,
}
GOOD = '{"title": "[title]", "keys": ["1:1"]}'
LIST_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {"id": {"type": "string"}, "text": {"type": "string"}},
        "required": ["id", "text"],
        "additionalProperties": False,
    },
}


def make(tmp_path, replies, **kwargs):
    fake = FakeAnthropic(replies)
    events: list[tuple] = []
    llm = AnthropicLLM(
        api_key=KEY,
        model=MODEL,
        cache=DiskCache(tmp_path / "cache"),
        client=fake,
        log_event=lambda kind, scope, data: events.append((kind, scope, data)) or True,
        **kwargs,
    )
    return llm, fake, events


def api_error(cls, status: int, message: str):
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls(message, response=httpx2.Response(status, request=request), body=None)


def test_a_valid_reply_is_returned_parsed(tmp_path):
    llm, fake, events = make(tmp_path, [GOOD])
    reply = llm.call_json(
        stage="outline", prompt="[prompt]", schema=SCHEMA, system="[system]", max_tokens=1000, label="1:1-1:7"
    )
    assert reply == {"title": "[title]", "keys": ["1:1"]}

    call = fake.calls[0]
    assert call["model"] == MODEL
    assert call["messages"] == [{"role": "user", "content": "[prompt]"}]
    assert call["system"] == "[system]"
    assert call["max_tokens"] == 1000 + THINKING_ALLOWANCE
    assert "temperature" not in call  # the current API refuses it on every model
    assert call["output_config"]["effort"] == "medium"
    # Structured output: a JSON schema the API's grammar accepts.
    sent = call["output_config"]["format"]
    assert sent["type"] == "json_schema"
    assert sent["schema"]["additionalProperties"] is False
    assert "maxLength" not in sent["schema"]["properties"]["title"]  # enforced here instead
    # Anthropic's opt-in fallback for declined requests.
    assert call["beta"] and call["fallbacks"] == "default"


def test_every_real_call_logs_its_tokens(tmp_path):
    reply = model_message(GOOD, input_tokens=1234, output_tokens=56)
    llm, fake, events = make(tmp_path, [reply])
    llm.call_json(stage="lesson", prompt="[prompt]", schema=SCHEMA, label="2:142-2:252")
    assert events == [
        (
            "llm_call",
            "lesson",
            {
                "label": "2:142-2:252",
                "model": MODEL,
                "input_tokens": 1234,
                "output_tokens": 56,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        )
    ]


def test_token_rows_reach_the_event_log_table(app, tmp_path):
    fake = FakeAnthropic([model_message(GOOD, input_tokens=9, output_tokens=4)])
    llm = AnthropicLLM(api_key=KEY, model=MODEL, cache=DiskCache(tmp_path / "cache"), client=fake)
    llm.call_json(stage="duas", prompt="[prompt]", schema=SCHEMA, label="1:1-2:141")
    with db.session_scope() as s:
        row = s.execute(select(EventLog).where(EventLog.kind == "llm_call")).scalar_one()
    assert row.scope == "duas"
    assert row.data["input_tokens"] == 9 and row.data["output_tokens"] == 4
    assert row.data["label"] == "1:1-2:141" and row.data["model"] == MODEL


def test_an_invalid_reply_is_asked_for_once_more(tmp_path):
    too_long = '{"title": "a title that is far too long", "keys": ["1:1"]}'
    llm, fake, events = make(tmp_path, [too_long, GOOD])
    assert llm.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA)["title"] == "[title]"
    assert len(fake.calls) == 2 and len(events) == 2  # both calls cost tokens, both are logged
    second = fake.calls[1]["messages"][0]["content"]
    assert second.startswith("[prompt]") and "rejected" in second and "too long" in second


def test_two_invalid_replies_raise_llm_error(tmp_path):
    llm, fake, events = make(tmp_path, ["not json at all", '{"title": "[t]", "keys": []}'])
    with pytest.raises(LLMError) as caught:
        llm.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA)
    assert "twice" in str(caught.value)
    assert len(fake.calls) == 2
    # A failed call is never cached: the next one asks again.
    fake.replies.append(GOOD)
    assert llm.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA)["keys"] == ["1:1"]


def test_an_unchanged_call_is_served_from_the_cache(tmp_path):
    llm, fake, events = make(tmp_path, [GOOD])
    first = llm.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA, label="a")
    second = llm.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA, label="b")
    assert first == second
    assert len(fake.calls) == 1 and len(events) == 1  # the rerun cost nothing

    # A second client (a rerun of a script) reads the same files.
    other, other_fake, other_events = make(tmp_path, [])
    assert other.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA) == first
    assert other_fake.calls == [] and other_events == []


def test_the_cache_key_covers_stage_version_model_and_input(tmp_path, monkeypatch):
    llm, fake, _ = make(tmp_path, [GOOD] * 5)
    llm.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA)
    llm.call_json(stage="outline", prompt="[another prompt]", schema=SCHEMA)
    llm.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA, system="[system]")
    assert len(fake.calls) == 3

    monkeypatch.setitem(versions.STAGE_VERSIONS, "outline", versions.STAGE_VERSIONS["outline"] + 1)
    llm.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA)
    assert len(fake.calls) == 4  # a raised stage version asks again

    fake_two = FakeAnthropic([GOOD])
    other = AnthropicLLM(
        api_key=KEY, model="claude-other-model", cache=llm.cache, client=fake_two, log_event=lambda *a: True
    )
    other.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA)
    assert len(fake_two.calls) == 1  # another model asks again


def test_the_cache_key_is_the_same_hash_as_before_replies_could_be_forgotten(tmp_path):
    # The name of a cached reply must never change: a changed name would orphan
    # every reply already saved in data/cache/ and make each night cost again.
    llm, fake, _ = make(tmp_path, [GOOD])
    key = llm.cache_key(stage="outline", prompt="[prompt]", schema=SCHEMA, system="[system]", max_tokens=1000)
    assert key == DiskCache.key(
        "llm", "outline", versions.STAGE_VERSIONS["outline"], MODEL, "medium", "[system]", "[prompt]",
        SCHEMA, 1000,
    )
    # The label is not part of it, and the defaults are call_json's own.
    assert llm.cache_key(stage="outline", prompt="[prompt]", schema=SCHEMA) == DiskCache.key(
        "llm", "outline", versions.STAGE_VERSIONS["outline"], MODEL, "medium", "", "[prompt]", SCHEMA, 4096
    )
    # It is the name the reply is really stored under.
    llm.call_json(
        stage="outline", prompt="[prompt]", schema=SCHEMA, system="[system]", max_tokens=1000, label="a"
    )
    stored = llm.cache.get("llm", key)
    assert stored["reply"] == {"title": "[title]", "keys": ["1:1"]} and stored["label"] == "a"


def test_a_forgotten_reply_is_asked_for_again_and_the_others_stay(tmp_path):
    second = '{"title": "[second]", "keys": ["1:2"]}'
    llm, fake, events = make(tmp_path, [GOOD, GOOD, second])
    llm.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA)
    llm.call_json(stage="outline", prompt="[other prompt]", schema=SCHEMA)
    key = llm.cache_key(stage="outline", prompt="[prompt]", schema=SCHEMA)

    assert llm.forget([key, key, "a-key-that-was-never-stored"]) == 2
    assert llm.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA)["title"] == "[second]"
    assert len(fake.calls) == 3 and len(events) == 3  # the forgotten call was paid for again
    llm.call_json(stage="outline", prompt="[other prompt]", schema=SCHEMA)
    llm.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA)
    assert len(fake.calls) == 3  # the other reply was never lost, and the new one is cached

    # With no cache folder there is nothing to forget, and nothing goes wrong.
    plain = AnthropicLLM(api_key=KEY, model=MODEL, client=FakeAnthropic([]), log_event=lambda *a: True)
    assert plain.forget([key]) == 1


def test_a_list_schema_is_wrapped_for_the_api_and_unwrapped_again(tmp_path):
    llm, fake, _ = make(tmp_path, ['{"result": [{"id": "a", "text": "[text]"}]}'])
    reply = llm.call_json(stage="translate", prompt="[prompt]", schema=LIST_SCHEMA)
    assert reply == [{"id": "a", "text": "[text]"}]
    sent = fake.calls[0]["output_config"]["format"]["schema"]
    assert sent["type"] == "object" and sent["required"] == ["result"]
    assert sent["properties"]["result"]["type"] == "array"


def test_a_reply_cut_off_at_max_tokens_gets_more_room(tmp_path):
    cut = model_message('{"title": "[ti', stop_reason="max_tokens")
    llm, fake, _ = make(tmp_path, [cut, GOOD])
    assert llm.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA, max_tokens=500)["title"] == "[title]"
    assert fake.calls[0]["max_tokens"] == 500 + THINKING_ALLOWANCE
    assert fake.calls[1]["max_tokens"] == 1000 + THINKING_ALLOWANCE


def test_the_quiz_writer_is_asked_with_its_own_effort_and_more_room_to_think(tmp_path):
    assert STAGE_EFFORT == {"quiz": "low"} and STAGE_THINKING_ALLOWANCE == {"quiz": 10000}
    llm, fake, _ = make(tmp_path, [GOOD, GOOD])
    llm.call_json(stage="quiz", prompt="[prompt]", schema=SCHEMA, max_tokens=6000)
    llm.call_json(stage="quiz_check", prompt="[prompt]", schema=SCHEMA, max_tokens=3000)
    writer, reader = fake.calls
    assert writer["output_config"]["effort"] == "low" and writer["max_tokens"] == 6000 + 10000
    assert reader["output_config"]["effort"] == "medium" and reader["max_tokens"] == 3000 + THINKING_ALLOWANCE
    # The effort a reply was written with is part of its name; the room to think is not.
    assert llm.cache_key(stage="quiz", prompt="[prompt]", schema=SCHEMA, max_tokens=6000) == DiskCache.key(
        "llm", "quiz", versions.STAGE_VERSIONS["quiz"], MODEL, "low", "", "[prompt]", SCHEMA, 6000
    )
    assert llm.effort_for("quiz") == "low" and llm.effort_for("outline") == "medium"


def test_a_client_made_with_no_effort_sends_none_for_any_stage(tmp_path):
    llm, fake, _ = make(tmp_path, [GOOD], effort=None)
    llm.call_json(stage="quiz", prompt="[prompt]", schema=SCHEMA)
    assert "effort" not in fake.calls[0]["output_config"] and llm.effort_for("quiz") is None


def test_a_quiz_reply_cut_off_keeps_its_room_to_think_when_asked_again(tmp_path):
    cut = model_message('{"title": "[ti', stop_reason="max_tokens")
    llm, fake, _ = make(tmp_path, [cut, GOOD])
    llm.call_json(stage="quiz", prompt="[prompt]", schema=SCHEMA, max_tokens=500)
    assert [call["max_tokens"] for call in fake.calls] == [500 + 10000, 1000 + 10000]


def test_a_declined_request_raises_llm_error_without_a_retry(tmp_path):
    declined = model_message("", stop_reason="refusal", category="general_harms")
    llm, fake, events = make(tmp_path, [declined])
    with pytest.raises(LLMError) as caught:
        llm.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA)
    assert "declined" in str(caught.value) and "general_harms" in str(caught.value)
    assert len(fake.calls) == 1 and len(events) == 1


def test_a_schema_the_api_refuses_falls_back_to_a_plain_json_instruction(tmp_path):
    refused = api_error(anthropic.BadRequestError, 400, "output_config.format.schema: too complex")
    llm, fake, _ = make(tmp_path, [refused, "```json\n" + GOOD + "\n```"])
    assert llm.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA, system="[system]")["title"] == "[title]"
    plain = fake.calls[1]
    assert "format" not in plain["output_config"]
    assert plain["system"].startswith("[system]") and "JSON Schema" in plain["system"]
    # The same schema skips the grammar from now on.
    fake.replies.append(GOOD)
    llm.call_json(stage="outline", prompt="[new prompt]", schema=SCHEMA)
    assert "format" not in fake.calls[2]["output_config"]


def test_fallbacks_are_dropped_when_the_api_does_not_take_them(tmp_path):
    refused = api_error(anthropic.BadRequestError, 400, "unknown beta: server-side-fallback")
    llm, fake, _ = make(tmp_path, [refused, GOOD, GOOD])
    llm.call_json(stage="outline", prompt="[prompt]", schema=SCHEMA)
    llm.call_json(stage="outline", prompt="[prompt two]", schema=SCHEMA)
    assert [c["beta"] for c in fake.calls] == [True, False, False]
    assert "fallbacks" not in fake.calls[1]


def test_api_failures_become_llm_errors_that_never_show_the_key(tmp_path):
    cases = [
        (api_error(anthropic.AuthenticationError, 401, f"invalid x-api-key {KEY}"), "ANTHROPIC_API_KEY"),
        (api_error(anthropic.NotFoundError, 404, "model not found"), "LLM_MODEL"),
        (api_error(anthropic.RateLimitError, 429, "slow down"), "rate limit"),
        (api_error(anthropic.BadRequestError, 400, f"credit balance too low {KEY}"), "refused"),
        (api_error(anthropic.InternalServerError, 500, "oops"), "500"),
        (anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com")), "reached"),
    ]
    for error, expected in cases:
        llm, fake, events = make(tmp_path, [error])
        with pytest.raises(LLMError) as caught:
            llm.call_json(stage="outline", prompt=f"[prompt {expected}]", schema=SCHEMA)
        assert expected in str(caught.value)
        assert KEY not in str(caught.value) and KEY not in repr(llm)
        assert events == []  # nothing was spent


def test_a_bad_schema_is_reported_before_any_call(tmp_path):
    llm, fake, _ = make(tmp_path, [])
    with pytest.raises(LLMError):
        llm.call_json(stage="outline", prompt="[prompt]", schema={"type": "no-such-type"})
    assert fake.calls == []


def test_the_real_client_is_built_with_an_explicit_key_and_base_url(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://somewhere-else.test")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-the-environment")
    llm = AnthropicLLM(api_key=KEY, model=MODEL)
    assert str(llm._client.base_url).rstrip("/") == "https://api.anthropic.com"
    assert llm._client.api_key == KEY
    typed: LLM = llm  # the Protocol in app/providers/types.py
    assert typed.model == MODEL

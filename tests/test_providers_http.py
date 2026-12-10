"""The shared HTTP helper: retries, Retry-After, and the disk cache."""

from __future__ import annotations

import json

import pytest
import requests

from app.providers.http import DiskCache, HttpClient, HttpError
from helpers_providers import FakeResponse, FakeSession, Sleeps

URL = "https://example.test/v1/thing"


def make(tmp_path, answers, **kwargs):
    sleeps = Sleeps()
    session = FakeSession(answers)
    cache = kwargs.pop("cache", None) or DiskCache(tmp_path / "cache")
    client = HttpClient(namespace="t", cache=cache, session=session, sleep=sleeps, **kwargs)
    return client, session, sleeps


def test_a_good_answer_is_returned_and_cached(tmp_path):
    client, session, _ = make(tmp_path, [{"n": 1}])
    first = client.request("GET", URL, params={"a": 1})
    second = client.request("GET", URL, params={"a": 1})
    assert first.data == {"n": 1} and not first.from_cache
    assert second.data == {"n": 1} and second.from_cache
    assert len(session.calls) == 1


def test_cache_key_covers_query_and_body_but_not_headers(tmp_path):
    client, session, _ = make(tmp_path, [{"n": 1}, {"n": 2}, {"n": 3}])
    client.request("POST", URL, json_body={"q": "one"}, headers={"Authorization": "Bearer first"})
    again = client.request("POST", URL, json_body={"q": "one"}, headers={"Authorization": "Bearer other"})
    other_body = client.request("POST", URL, json_body={"q": "two"})
    other_query = client.request("POST", URL, json_body={"q": "one"}, params={"page": 2})
    assert again.from_cache
    assert other_body.data == {"n": 2} and other_query.data == {"n": 3}


def test_cache_files_never_hold_headers_or_auth(tmp_path):
    client, _, _ = make(tmp_path, [{"n": 1}], secrets=("s3cret-value",))
    client.request(
        "GET", URL, headers={"Authorization": "Bearer s3cret-value"}, auth=("id", "s3cret-value")
    )
    files = list((tmp_path / "cache").rglob("*.json"))
    assert len(files) == 1
    assert "s3cret-value" not in files[0].read_text(encoding="utf-8")
    assert json.loads(files[0].read_text(encoding="utf-8"))["data"] == {"n": 1}


def test_cache_can_be_turned_off(tmp_path):
    client, session, _ = make(tmp_path, [{"n": 1}, {"n": 2}], cache=DiskCache(tmp_path / "c", enabled=False))
    assert client.request("GET", URL).data == {"n": 1}
    assert client.request("GET", URL).data == {"n": 2}
    assert not (tmp_path / "c").exists()

    client, session, _ = make(tmp_path, [{"n": 1}, {"n": 2}])
    client.request("GET", URL, use_cache=False)
    assert client.request("GET", URL, use_cache=False).data == {"n": 2}


def test_an_unwritable_cache_folder_just_does_not_cache(tmp_path):
    blocker = tmp_path / "a-file"
    blocker.write_text("not a folder")
    cache = DiskCache(blocker / "cache")  # cannot be created: its parent is a file
    client, session, _ = make(tmp_path, [{"n": 1}, {"n": 2}], cache=cache)
    assert client.request("GET", URL).data == {"n": 1}
    assert client.request("GET", URL).data == {"n": 2}  # sent again, no crash
    assert cache.enabled is False


def test_a_stored_answer_can_be_deleted_and_is_then_asked_for_again(tmp_path):
    client, session, _ = make(tmp_path, [{"n": 1}, {"n": 2}, {"n": 3}])
    client.request("GET", URL, params={"a": 1})
    client.request("GET", URL, params={"a": 2})
    key = client.cache_key("GET", URL, {"a": 1}, None)
    assert client.cache.delete("t", key) is True
    assert client.cache.get("t", key) is None
    assert client.request("GET", URL, params={"a": 1}).data == {"n": 3}  # sent again
    assert client.request("GET", URL, params={"a": 2}).from_cache  # the other answer is untouched
    assert len(session.calls) == 3


def test_deleting_never_raises(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path / "cache")
    assert cache.delete("t", "never-stored") is True  # nothing there: nothing to do
    assert DiskCache(None).delete("t", "k") is True and DiskCache(tmp_path / "c", enabled=False).delete("t", "k")

    # A file that cannot be removed is not served again by this process ...
    cache.put("t", "stuck", {"n": 1})
    cache.put("t", "other", {"n": 2})

    def refuse(path, *args, **kwargs):
        raise PermissionError("read-only folder")

    monkeypatch.setattr("app.providers.http.os.unlink", refuse)
    assert cache.delete("t", "stuck") is False
    assert cache.get("t", "stuck") is None and cache.get("t", "other") == {"n": 2}
    assert cache.enabled is True
    # ... until something new is stored under its name.
    assert cache.put("t", "stuck", {"n": 3}) and cache.get("t", "stuck") == {"n": 3}


def test_server_errors_are_retried_with_growing_waits(tmp_path):
    client, session, sleeps = make(
        tmp_path, [FakeResponse(503, {"message": "busy"}), FakeResponse(500), {"ok": True}]
    )
    assert client.request("GET", URL).data == {"ok": True}
    assert len(session.calls) == 3
    assert len(sleeps.waits) == 2 and sleeps.waits[1] > sleeps.waits[0] >= 1.0


def test_network_errors_are_retried_then_reported(tmp_path):
    client, session, sleeps = make(tmp_path, [requests.ConnectionError("down"), {"ok": True}])
    assert client.request("GET", URL).data == {"ok": True}

    client, session, sleeps = make(tmp_path, [requests.Timeout("slow")] * 4, retries=3)
    with pytest.raises(HttpError) as caught:
        client.request("GET", URL, params={"x": 1})
    assert caught.value.status is None
    assert len(session.calls) == 4


def test_retry_after_is_honoured(tmp_path):
    client, session, sleeps = make(
        tmp_path, [FakeResponse(429, {"message": "slow down"}, {"Retry-After": "7"}), {"ok": True}]
    )
    assert client.request("GET", URL).data == {"ok": True}
    assert sleeps.waits == [7.0]


def test_a_very_long_retry_after_is_handed_back_not_slept(tmp_path):
    client, session, sleeps = make(
        tmp_path, [FakeResponse(429, {"message": "come back next week"}, {"Retry-After": "250000"})]
    )
    with pytest.raises(HttpError) as caught:
        client.request("GET", URL)
    assert caught.value.status == 429 and caught.value.retry_after == 250000
    assert sleeps.waits == []


def test_client_errors_are_not_retried_and_errors_are_not_cached(tmp_path):
    client, session, sleeps = make(tmp_path, [FakeResponse(404, {"message": "no such thing"}), {"ok": True}])
    with pytest.raises(HttpError) as caught:
        client.request("GET", URL)
    assert caught.value.status == 404 and "no such thing" in str(caught.value)
    assert sleeps.waits == []
    assert client.request("GET", URL).data == {"ok": True}  # the 404 was not cached


def test_a_retry_decider_can_refuse_a_retry(tmp_path):
    client, session, sleeps = make(tmp_path, [FakeResponse(429, {"data": {"reason": "week"}}), {"ok": True}])
    with pytest.raises(HttpError):
        client.request("GET", URL, retry_decider=lambda status, body, attempt: False)
    assert len(session.calls) == 1


def test_error_messages_never_show_a_secret(tmp_path):
    client, _, _ = make(
        tmp_path, [FakeResponse(401, {"message": "bad key s3cret-value given"})], secrets=("s3cret-value",)
    )
    with pytest.raises(HttpError) as caught:
        client.request("GET", URL, headers={"Authorization": "Bearer s3cret-value"})
    assert "s3cret-value" not in str(caught.value)


# -- tests never reach an outside service ------------------------------------------


def test_a_real_client_sends_nothing_while_tests_run(tmp_path):
    client = HttpClient(namespace="t", cache=DiskCache(tmp_path / "cache"))  # no stand-in session
    with pytest.raises(HttpError) as caught:
        client.request("GET", URL)
    assert "never called while tests run" in str(caught.value) and caught.value.status is None


def test_clients_from_the_factories_are_cut_off_in_tests(app, monkeypatch):
    from app import providers
    from app.config import reset_settings
    from app.providers.qaf import QafError
    from app.providers.types import LLMError

    for name in ("QF_CLIENT_ID", "QF_CLIENT_SECRET", "QAF_API_KEY", "PRIMER_ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, "test-value-never-real")
    reset_settings()
    providers.reset_providers()
    try:
        qaf, llm, quran = providers.get_qaf(), providers.get_llm(), providers.get_quran_provider()
        assert providers.get_qaf() is qaf  # built once
        assert not qaf.http.cache.enabled and not quran.http.cache.enabled  # no developer cache in tests
        with pytest.raises(QafError):
            qaf.search("[placeholder query]")
        assert qaf.searches_this_week() == 0  # an unsent search is not counted
        with pytest.raises(LLMError) as caught:
            llm.call_json(stage="outline", prompt="[prompt]", schema={"type": "object"})
        assert "never called while tests run" in str(caught.value)
        assert quran.get_verses.__self__ is quran
    finally:
        providers.reset_providers()
        reset_settings()


def test_a_missing_key_is_a_plain_not_configured_error(app, monkeypatch):
    from app import providers
    from app.config import reset_settings

    for name in ("QF_CLIENT_ID", "QF_CLIENT_SECRET", "QAF_API_KEY", "PRIMER_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, "")  # set to empty: a deleted variable would be refilled from .env
    reset_settings()
    providers.reset_providers()
    try:
        for getter, setting in (
            (providers.get_qaf, "QAF_API_KEY"),
            (providers.get_llm, "ANTHROPIC_API_KEY"),
            (providers.get_quran_provider, "QF_CLIENT_ID"),
        ):
            with pytest.raises(providers.ProviderNotConfigured) as caught:
                getter()
            assert setting in str(caught.value)
        stand_in = object()
        providers.set_providers(qaf=stand_in)
        assert providers.get_qaf() is stand_in
    finally:
        providers.reset_providers()
        reset_settings()

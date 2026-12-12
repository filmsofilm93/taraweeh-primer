"""A night that failed can be built again: the next attempt asks the model afresh.

The model client caches every reply that matches its JSON schema. The
pipeline's own checks run later, so a reply can be cached and then fail a
check. Before the fix a failed night kept those replies, and every further
attempt (the lead's "Try again", the worker taking the row again, or
scripts/generate.py run again) was served the same replies and failed the
same way, for ever.

Here the real model client, the real Qaf client and their real disk cache
run on stand-ins for the two services (tests/helpers_retry.py). What is
proved, for the script's path and for the queue's:

- a failed build leaves none of its model replies behind, so the next
  attempt asks again and can succeed;
- Qaf answers are kept whatever happens, and no search is sent twice;
- a build that succeeds stays fully cached: building it again sends nothing;
- an Urdu translation that fails is made again without touching its
  English primer;
- a failure that is not the model's doing (the weekly Qaf stop, a process
  cut short) keeps the replies already paid for.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.orm import Session

from app import db, generation, nights
from app.config import reset_settings
from app.models import EventLog, Mosque, Primer
from app.pipeline import PipelineError, build_range, bundles, checks
from app.pipeline.replies import UsedReplies
from app.providers.http import DiskCache
from app.providers.types import QafBudgetReached
from tests.helpers_pipeline import en_and_ur_only  # noqa: F401 - a fixture
from tests.helpers_pipeline import (
    FROM_KEY,
    FakeLLM,
    FakeQaf,
    TO_KEY,
    good_detail,
    good_outline,
    quiz_check_reply,
    quote_reply,
    seed_verses,
    strings_reply,
)
from tests.helpers_retry import (
    PART_STAGES,
    kept_stages,
    ScriptedSDK,
    cached_qaf_answers,
    cached_replies,
    model_client,
    qaf_over_http,
    word_with_vowel_marks,
)

#: Written for English and Urdu; Arabic beside them: tests/test_arabic_pipeline.py.
pytestmark = pytest.mark.usefixtures("en_and_ur_only")

#: A lesson translation that the stand-in for a later, stricter check refuses.
REFUSED = "[a translation the last check refuses]"

#: The kinds of request a translation makes: the strings, each quotation,
#: the two optional parts, and the translated quiz answered blind.
URDU_WORK = {"strings", "quote_translation", "detail_strings", "quiz_strings", "quiz_check"}


class Kit:
    """One cache folder, one "Qaf", one "model", and the real clients on top of them."""

    def __init__(self, session, cache: DiskCache):
        self.session = session
        self.cache = cache
        self.qaf_server = FakeQaf()
        self.sdk = ScriptedSDK()
        self.qaf_options: dict = {}

    def clients(self):
        """A new pair of real clients on the same cache folder, as a new process would build them."""
        qaf, _ = qaf_over_http(self.qaf_server, self.cache, **self.qaf_options)
        return qaf, model_client(self.sdk, self.cache)

    def build(self, **options):
        """One run of the pipeline for the test range, as scripts/generate.py makes it."""
        qaf, llm = self.clients()
        try:
            return build_range(self.session, FROM_KEY, TO_KEY, qaf=qaf, llm=llm, **options)
        except BaseException:
            self.session.rollback()  # the script's session_scope does the same
            raise

    def sent(self) -> tuple[int, int, int]:
        """What has really been sent so far: (model calls, Qaf searches, Qaf passage fetches)."""
        return self.sdk.count(), len(self.qaf_server.searches), len(self.qaf_server.fetches)

    def logged(self, kind: str) -> int:
        """Rows of one kind in the app's own call log."""
        self.session.rollback()
        return int(self.session.scalar(
            select(func.count()).select_from(EventLog).where(EventLog.kind == kind)
        ))

    def statuses(self) -> dict[str, str]:
        self.session.rollback()
        self.session.expire_all()
        return {p.language: p.status for p in self.session.scalars(select(Primer))}


@pytest.fixture()
def kit(session, tmp_path, monkeypatch):
    monkeypatch.setattr("app.quran_store.ensure_range", lambda session, a, b: [])
    monkeypatch.setattr(generation, "_qaf_searches_this_week", lambda: 0)
    seed_verses(session)
    made = Kit(session, DiskCache(tmp_path / "cache"))
    monkeypatch.setattr(generation, "_providers", made.clients)
    return made


def overlapping_outline() -> dict:
    """An outline that matches its JSON schema and fails a content check: two themes overlap."""
    bad = good_outline()
    bad["themes"][1]["from_key"] = "1:7"
    return bad


def strings_marked_twice():
    """Prompt 3 replies: the first two hold a word written with its vowel marks, the rest are sound."""
    marked = word_with_vowel_marks()
    asked = {"n": 0}

    def strings(prompt):
        asked["n"] += 1
        reply = strings_reply(prompt)
        if asked["n"] <= 2:
            reply[1]["text"] += f" {marked}"
        return reply

    return strings


def lesson_refused_once():
    """Prompt 2 replies: the first lesson carries the translation the stricter check refuses."""
    asked = {"lesson": 0}

    def quote(prompt):
        if "Purpose: lesson on a verse" in prompt:
            asked["lesson"] += 1
            if asked["lesson"] == 1:
                return quote_reply(prompt, quote_translation=REFUSED)
        return quote_reply(prompt)

    return quote


def without_date(content: dict) -> dict:
    """A primer's content without the moment it was made."""
    report = {k: v for k, v in content["report"].items() if k != "generated_at"}
    return {**content, "report": report}


# -- the script's path: build_range, run again --------------------------------


def test_a_night_whose_outline_failed_is_asked_afresh_when_it_is_built_again(kit):
    # The model's first two outlines match the schema and fail a content check; the third is sound.
    kit.sdk = ScriptedSDK(outline=[overlapping_outline(), overlapping_outline(), good_outline()])

    with pytest.raises(PipelineError, match="overlaps"):
        kit.build()
    assert kit.sdk.kinds() == ["outline", "outline"]  # asked, then asked once more with the reasons
    assert cached_replies(kit.cache) == 0  # neither reply is left to be served again
    assert kit.statuses() == {}

    # The same command again: the model is asked afresh and the night is made.
    primers = kit.build()
    assert {language: p.status for language, p in primers.items()} == {"en": "ready", "ur": "ready"}
    assert kit.sdk.count("outline") == 3
    first_time = kit.sent()
    assert first_time[1] > 0 and kit.logged(EventLog.QAF_SEARCH) == first_time[1]
    assert kit.logged(EventLog.LLM_CALL) == first_time[0]

    # A third run of the now-ready night sends nothing at all.
    kit.build()
    assert kit.sent() == first_time
    # Nor does building it again from scratch: every reply and every search is in the cache.
    english_before = without_date(primers["en"].content)
    again = kit.build(force=True)
    assert kit.sent() == first_time
    assert kit.logged(EventLog.LLM_CALL) == first_time[0]
    assert kit.logged(EventLog.QAF_SEARCH) == first_time[1]
    assert without_date(again["en"].content) == english_before


def test_replies_that_failed_a_later_check_are_not_served_again_and_no_search_is_repeated(kit, monkeypatch):
    # A stricter last check stands in for any check that runs after a stage's own.
    real = checks.content_problems

    def stricter(content, passage_sentences, **options):
        problems = real(content, passage_sentences, **options)
        if (content.get("lesson") or {}).get("quote_translation") == REFUSED:
            problems.append("lesson: [refused by a check that runs after the stage's own]")
        return problems

    monkeypatch.setattr(checks, "content_problems", stricter)
    kit.sdk = ScriptedSDK(quote=lesson_refused_once())

    # The first build goes all the way through its searches, then fails the last check.
    with pytest.raises(PipelineError, match="failed its checks"):
        kit.build()
    first = kit.sent()
    asked_first = kit.sdk.kinds()
    assert first[1] > 0 and first[2] > 0 and "outline" in asked_first and "quote" in asked_first
    # Every reply the failed build used is forgotten, apart from those of the
    # two optional parts, which passed their own checks.
    assert kept_stages(kit.cache) == PART_STAGES
    assert cached_qaf_answers(kit.cache) > 0  # every Qaf answer is kept
    assert kit.statuses() == {}

    # The retry asks the model again for every English stage but the two
    # optional parts, whose saved replies are served, and sends Qaf nothing.
    primers = kit.build(languages=("en",))
    assert primers["en"].status == "ready"
    assert primers["en"].content["lesson"]["quote_translation"] != REFUSED
    afresh = [kind for kind in asked_first if kind not in PART_STAGES]
    assert kit.sdk.kinds()[len(asked_first):] == afresh  # the same questions, asked afresh
    assert "detail" in primers["en"].content and "quiz" in primers["en"].content
    assert kit.sent()[1:] == first[1:]  # no search and no passage fetch reached Qaf again
    assert kit.logged(EventLog.QAF_SEARCH) == first[1]

    # And the ready night is fully cached.
    ready = kit.sent()
    kit.build(languages=("en",), force=True)
    assert kit.sent() == ready


def test_an_urdu_translation_that_failed_is_made_again_without_rebuilding_the_english_primer(kit):
    kit.sdk = ScriptedSDK(strings=strings_marked_twice())

    with pytest.raises(PipelineError, match="vowel marks or inside ornate brackets"):
        kit.build()
    assert kit.statuses() == {"en": "ready"}
    english_calls = [kind for kind in kit.sdk.kinds() if kind != "strings"]
    assert kit.sdk.count("strings") == 2
    # The two Urdu replies are forgotten; every English reply is still saved.
    assert cached_replies(kit.cache) == len(english_calls)
    after_failure = kit.sent()

    primers = kit.build()
    assert {language: p.status for language, p in primers.items()} == {"en": "ready", "ur": "ready"}
    new = kit.sdk.kinds()[after_failure[0]:]
    assert new[0] == "strings" and set(new) == URDU_WORK  # Urdu work only
    assert kit.sdk.count("strings") == 3  # asked once more, afresh
    assert kit.sent()[1:] == after_failure[1:]  # Qaf heard nothing

    ready = kit.sent()
    kit.build(force=True)  # both languages again, all from the cache
    assert kit.sent() == ready


def test_the_weekly_qaf_stop_keeps_the_replies_already_paid_for(kit):
    kit.qaf_options = {"weekly_stop": 0}  # every search is refused before it is sent
    with pytest.raises(QafBudgetReached):
        kit.build()
    assert kit.sdk.kinds() == ["outline"] and kit.qaf_server.searches == []
    assert cached_replies(kit.cache) == 1  # the stop is not the model's doing: its outline is kept

    kit.qaf_options = {}
    primers = kit.build()
    assert primers["en"].status == "ready"
    assert kit.sdk.count("outline") == 1  # not paid for twice


def test_a_build_cut_short_keeps_its_replies(kit):
    # The process is stopped (Ctrl-C) while the du'as are being asked for.
    kit.sdk = ScriptedSDK(duas=[KeyboardInterrupt(), {"duas": ["2:5"]}])
    with pytest.raises(KeyboardInterrupt):
        kit.build()
    saved = cached_replies(kit.cache)
    assert saved >= 2 and kit.sdk.count("outline") == 1

    primers = kit.build()
    assert primers["en"].status == "ready" and primers["en"].content["duas"] == ["2:5"]
    assert kit.sdk.count("outline") == 1  # the run carried on from what was saved


def test_a_reply_the_model_client_could_not_use_fails_cleanly_and_leaves_nothing_behind(kit):
    # Both outlines break the JSON schema: the client itself refuses them and caches nothing.
    kit.sdk = ScriptedSDK(outline=[{"summary": "[no themes]"}, {"summary": "[no themes]"}, good_outline()])
    with pytest.raises(PipelineError, match="outline could not be written"):
        kit.build()
    assert cached_replies(kit.cache) == 0
    assert kit.build()["en"].status == "ready"


# -- the script itself: the same command, run again ---------------------------


@pytest.fixture()
def script_database(tmp_path, monkeypatch):
    """A database file of the test's own for scripts/generate.py, with the test range's verses and no key."""
    for name in ("QAF_API_KEY", "PRIMER_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY", "QF_CLIENT_ID", "QF_CLIENT_SECRET"):
        monkeypatch.setenv(name, "")
    path = tmp_path / "script.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path}")
    reset_settings()
    engine = create_engine(f"sqlite:///{path}", future=True)
    db.Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed_verses(session)
        session.commit()
    engine.dispose()
    yield path
    db.session.remove()
    monkeypatch.undo()
    reset_settings()


def test_the_generate_script_run_again_makes_the_night_that_failed(script_database, tmp_path, monkeypatch, capsys):
    from scripts import generate

    # One night of the plan, cut down to the test range; the script's files go to the test's folder.
    night = replace(nights.compute_nights("juz", {}, {})[0], from_key=FROM_KEY, to_key=TO_KEY)
    monkeypatch.setattr(nights, "compute_nights", lambda *args, **options: [night])
    monkeypatch.setattr("app.quran_store.ensure_range", lambda session, a, b: [])
    monkeypatch.setattr(generate, "REVIEW_FILE", tmp_path / "review.md")
    monkeypatch.setattr(bundles, "PRIMERS_DIR", tmp_path / "primers")
    cache, server = DiskCache(tmp_path / "cache"), FakeQaf()
    sdk = ScriptedSDK(outline=[overlapping_outline(), overlapping_outline(), good_outline()])
    monkeypatch.setattr("app.providers.get_qaf", lambda: qaf_over_http(server, cache)[0])
    monkeypatch.setattr("app.providers.get_llm", lambda: model_client(sdk, cache))
    command = ["--nights", "1"]

    # The first run: the night fails, the script says so and says what to do.
    assert generate.main(command) == 1
    said = capsys.readouterr().out
    assert "FAILED:" in said and "Failed:\n  - night 1:" in said and "overlaps" in said
    assert "To try a failed night again, run the same command once more." in said
    assert sdk.kinds() == ["outline", "outline"] and cached_replies(cache) == 0
    assert not list((tmp_path / "primers").glob("*.json"))

    # The same command again: the model is asked afresh and both languages are written out.
    assert generate.main(command) == 0
    said = capsys.readouterr().out
    assert "Failed:" not in said and "run the same command" not in said
    assert sdk.count("outline") == 3
    assert len(list((tmp_path / "primers").glob("*.json"))) == 2
    made = (sdk.count(), len(server.searches), len(server.fetches))
    assert made[1] > 0

    # A third time: the night is ready, so nothing is built and nothing is sent.
    assert generate.main(command) == 0
    assert "Nothing to build." in capsys.readouterr().out
    assert (sdk.count(), len(server.searches), len(server.fetches)) == made


# -- the queue's path: "Try again" and the worker -----------------------------


def make_mosque(session) -> Mosque:
    mosque = Mosque(
        slug="test-masjid", name="[mosque name]", timezone="America/Edmonton", pin_hash="[hash]",
        preset="juz", first_night=date(2026, 12, 1),
    )
    session.add(mosque)
    session.commit()
    return mosque


def work_until_idle(monkeypatch) -> None:
    """Run the worker's own loop in this thread until it finds nothing more to take."""

    class Wake:
        def wait(self, seconds):
            generation._stop.set()

        def clear(self):
            pass

        def set(self):
            pass

    monkeypatch.setattr(generation, "_wake", Wake())
    generation._stop.clear()
    try:
        generation._work()
    finally:
        generation._stop.clear()


def test_try_again_asks_the_model_afresh_and_the_worker_makes_the_night(kit, monkeypatch):
    mosque = make_mosque(kit.session)
    kit.sdk = ScriptedSDK(outline=[overlapping_outline(), overlapping_outline(), good_outline()])
    generation.enqueue_range(kit.session, FROM_KEY, TO_KEY, mosque=mosque)
    work_until_idle(monkeypatch)
    assert kit.statuses() == {"en": "failed", "ur": "failed"}
    english = generation.find_primer(kit.session, FROM_KEY, TO_KEY, "en")
    assert "overlaps" in english.error
    assert kit.sdk.kinds() == ["outline", "outline"] and cached_replies(kit.cache) == 0

    # The lead presses "Try again".
    assert generation.retry_failed(kit.session, english, mosque=mosque).status == "queued"
    work_until_idle(monkeypatch)
    assert kit.statuses() == {"en": "ready", "ur": "ready"}
    assert kit.sdk.count("outline") == 3
    made = kit.sent()
    assert made[1] > 0 and kit.logged(EventLog.QAF_SEARCH) == made[1]

    # Nothing is left to do, and another look at the queue sends nothing.
    work_until_idle(monkeypatch)
    assert generation.run_pending() == 0 and kit.sent() == made


def test_try_again_after_a_failed_last_check_repeats_no_search(kit, monkeypatch):
    real = checks.content_problems

    def stricter(content, passage_sentences, **options):
        problems = real(content, passage_sentences, **options)
        if (content.get("lesson") or {}).get("quote_translation") == REFUSED:
            problems.append("lesson: [refused by a check that runs after the stage's own]")
        return problems

    monkeypatch.setattr(checks, "content_problems", stricter)
    kit.sdk = ScriptedSDK(quote=lesson_refused_once())
    generation.enqueue_range(kit.session, FROM_KEY, TO_KEY)
    assert generation.run_pending() == 1  # the English primer fails, and its translation with it
    assert kit.statuses() == {"en": "failed", "ur": "failed"}
    first = kit.sent()
    assert first[1] > 0 and kept_stages(kit.cache) == PART_STAGES and cached_qaf_answers(kit.cache) > 0

    english = generation.find_primer(kit.session, FROM_KEY, TO_KEY, "en")
    generation.retry_failed(kit.session, english)
    assert generation.run_pending() == 2
    assert kit.statuses() == {"en": "ready", "ur": "ready"}
    assert kit.sent()[1:] == first[1:]  # the searches were answered once, and never sent again
    assert kit.logged(EventLog.QAF_SEARCH) == first[1]


def test_try_again_for_a_failed_urdu_translation_leaves_the_english_primer_alone(kit, monkeypatch):
    kit.sdk = ScriptedSDK(strings=strings_marked_twice())
    generation.enqueue_range(kit.session, FROM_KEY, TO_KEY)
    work_until_idle(monkeypatch)
    assert kit.statuses() == {"en": "ready", "ur": "failed"}
    urdu = generation.find_primer(kit.session, FROM_KEY, TO_KEY, "ur")
    assert "vowel marks or inside ornate brackets" in urdu.error
    english = generation.find_primer(kit.session, FROM_KEY, TO_KEY, "en")
    english_made = (english.id, english.updated_at, without_date(english.content))
    after_failure = kit.sent()

    assert generation.retry_failed(kit.session, urdu).status == "queued"
    assert kit.statuses() == {"en": "ready", "ur": "queued"}  # only the translation went back
    work_until_idle(monkeypatch)
    assert kit.statuses() == {"en": "ready", "ur": "ready"}
    new = kit.sdk.kinds()[after_failure[0]:]
    assert new[0] == "strings" and set(new) == URDU_WORK
    assert kit.sent()[1:] == after_failure[1:]  # no search, no passage fetch

    kit.session.expire_all()
    english = generation.find_primer(kit.session, FROM_KEY, TO_KEY, "en")
    assert (english.id, english.updated_at, without_date(english.content)) == english_made


def test_a_night_left_by_a_dead_process_carries_on_from_its_saved_replies(kit):
    # The process dies while the du'as are asked for: the row is left "generating".
    kit.sdk = ScriptedSDK(duas=[KeyboardInterrupt(), {"duas": ["2:5"]}])
    generation.enqueue_range(kit.session, FROM_KEY, TO_KEY)
    with pytest.raises(KeyboardInterrupt):
        generation.run_pending()
    assert kit.statuses() == {"en": "generating", "ur": "queued"}
    saved = cached_replies(kit.cache)
    assert saved >= 2

    # Thirty minutes later the row is released, and the build picks up where it stopped.
    long_ago = datetime.now(timezone.utc) - generation.STALE_AFTER - timedelta(minutes=1)
    with db.session_scope() as other:
        other.execute(update(Primer).where(Primer.language == "en").values(updated_at=long_ago))
    assert generation.run_pending() == 2
    assert kit.statuses() == {"en": "ready", "ur": "ready"}
    assert kit.sdk.count("outline") == 1  # the outline it had paid for was not asked for again


# -- the note of what a build used --------------------------------------------


def test_a_model_stand_in_without_a_cache_is_passed_through_unchanged():
    fake = FakeLLM()
    used = UsedReplies(fake)
    prompt = "Below is tonight's range [placeholder]"
    reply = used.call_json(
        stage="duas", prompt=prompt, schema={"type": "object"}, system="[system]", max_tokens=6000,
        label="1:1-2:5|en",
    )
    assert reply == {"duas": ["2:5", "1:5"]} and used.model == "fake-model"
    assert fake.calls == [
        {"kind": "duas", "stage": "duas", "prompt": prompt, "system": "[system]", "label": "1:1-2:5|en"}
    ]
    assert used.keys == [] and used.forget() == 0


def test_the_note_holds_the_very_names_the_replies_are_cached_under(tmp_path):
    cache = DiskCache(tmp_path / "cache")
    sdk = ScriptedSDK()
    used = UsedReplies(model_client(sdk, cache))
    call = dict(stage="duas", prompt="Below is tonight's range [placeholder]", schema={"type": "object"})
    used.call_json(**call, label="first")
    used.call_json(**call, label="second")  # read from the cache: used all the same
    assert sdk.count() == 1 and cached_replies(cache) == 1
    assert [path.stem for path in (cache.directory / "llm").glob("*.json")] == [used.keys[0]]
    assert used.forget() == 1 and cached_replies(cache) == 0 and used.keys == []


def test_trouble_while_forgetting_never_hides_why_the_build_failed(kit, monkeypatch):
    from app.providers.llm import AnthropicLLM

    def broken(self, keys):
        raise OSError("the cache folder went away")

    monkeypatch.setattr(AnthropicLLM, "forget", broken)
    kit.sdk = ScriptedSDK(outline=[overlapping_outline()])
    with pytest.raises(PipelineError, match="overlaps"):
        kit.build()


# -- the two optional parts keep their own note of replies ----------------------


def test_a_failed_optional_part_forgets_its_own_replies_and_no_other(kit):
    untiled = good_detail(spans=[("1:1", "1:6"), ("2:1", "2:3"), ("2:4", "2:5")])
    kit.sdk = ScriptedSDK(detail=[untiled, untiled, good_detail()])

    primers = kit.build()
    english = primers["en"].content
    assert primers["en"].status == "ready" and "detail" not in english and "quiz" in english
    asked = kit.sdk.kinds()
    assert asked.count("detail") == 2
    # The two summaries that failed are forgotten; every other reply is still saved.
    assert "detail" not in kept_stages(kit.cache) and {"outline", "quiz", "quiz_check"} <= kept_stages(kit.cache)
    assert cached_replies(kit.cache) == len(asked) - 2
    first = kit.sent()

    # Built again (as generate.py --force does): only the summary, its second
    # reading and its translation are asked for; the rest is served from what
    # was saved.
    for primer in primers.values():
        kit.session.delete(primer)
    kit.session.commit()
    again = kit.build()
    assert "detail" in again["en"].content and "detail" in again["ur"].content
    assert without_date({**again["en"].content, "detail": None, "report": {}}) == without_date(
        {**english, "detail": None, "report": {}}
    )
    assert kit.sdk.kinds()[first[0]:] == ["detail", "detail_check", "detail_strings"]
    assert kit.sent()[1:] == first[1:]  # Qaf heard nothing


def test_a_failed_quiz_forgets_the_quiz_and_its_second_pass_only(kit):
    refuse = lambda prompt: quiz_check_reply(  # noqa: E731
        prompt, {1: {"kind": "blame"}, 2: {"kind": "words"}}
    )
    kit.sdk = ScriptedSDK(quiz_check=refuse)
    primers = kit.build()
    assert "quiz" not in primers["en"].content and "detail" in primers["en"].content
    assert kit.sdk.count("quiz") == 2
    assert not {"quiz", "quiz_check"} & kept_stages(kit.cache) and "detail" in kept_stages(kit.cache)

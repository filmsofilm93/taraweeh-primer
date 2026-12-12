"""scripts/add_word.py: the word of the night added to a stored night, and nothing else changed.

No network. A night is built with the repo's fakes (tests/helpers_pipeline.py)
from a stored Quran that has no word data, as nights 4 to 30 were, and its
bundles are written into the test's own folder. The script then runs over
that night in a database of its own, as the real run did: the bundles are
loaded, a stand-in for the Quran API fills in the word data, and a stand-in
model behind a reply cache answers only what is not saved.

Every verse, translation and model reply here is a placeholder such as
``[verse 2:2]`` or ``[why this word]`` (``helpers_pipeline``); the one book
passage is the saved Qaf answer in tests/fixtures/qaf/.
"""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app import db, nights, quran_store, versions
from app import providers as app_providers
from app.config import reset_settings
from app.models import EventLog, Passage, Primer, Verse
from app.pipeline import build_range, bundles, checks, costs, current_primer_key
from app.pipeline.quoting import Report
from app.providers.http import DiskCache
from app.providers.llm import CACHE_NAMESPACE, AnthropicLLM
from app.providers.types import LLMError, QafBudgetReached
from app.quran_meta import get_meta
from app.sources import get_sources
from scripts import add_word, generate
from tests.helpers_pipeline import en_and_ur_only  # noqa: F401 - a fixture
from tests.helpers_pipeline import (
    FROM_KEY,
    TO_KEY,
    FakeLLM,
    FakeQaf,
    dictionary_passage,
    placeholder_words,
    seed_verses,
    urdu_text,
)
from tests.helpers_providers import FakeAnthropic

#: Written for English and Urdu; Arabic beside them: tests/test_arabic_pipeline.py.
pytestmark = pytest.mark.usefixtures("en_and_ur_only")

KEY_SETTINGS = ("QAF_API_KEY", "PRIMER_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY", "QF_CLIENT_ID", "QF_CLIENT_SECRET")

#: When the stored night was built: the time its bundles carry.
BUILT = datetime(2026, 12, 11, 1, 2, 3)
BUILT_TEXT = "2026-12-11T01:02:03"

#: What the stand-in model answers when a translation's ids are wrong: a schema-valid
#: reply (so the cache keeps it) that Prompt 3's own check refuses.
WRONG_IDS = [[{"id": "[an id that was not asked for]", "text": "[اردو متن]"}]]


# --------------------------------------------------------------------------
# Stand-ins


class SavingLLM:
    """The fake model behind a reply cache, as the real client keeps one (app/providers/llm.py).

    Only a request with no saved reply reaches ``fake``, so ``fake.calls``
    is what the model was really asked. Like the real client it offers
    ``cache_key`` and ``forget``.
    """

    model = "fake-model"

    def __init__(self, cache: DiskCache, fake: FakeLLM | None = None):
        self.cache = cache
        self.fake = fake if fake is not None else FakeLLM()

    def cache_key(self, *, stage, prompt, schema, system=None, max_tokens=4096) -> str:
        return DiskCache.key(
            "llm", stage, versions.STAGE_VERSIONS.get(stage, 0), self.model, system or "", prompt, schema,
            max_tokens,
        )

    def call_json(self, *, stage, prompt, schema, system=None, max_tokens=4096, label=""):
        key = self.cache_key(stage=stage, prompt=prompt, schema=schema, system=system, max_tokens=max_tokens)
        stored = self.cache.get(CACHE_NAMESPACE, key)
        if isinstance(stored, dict) and "reply" in stored:
            return copy.deepcopy(stored["reply"])
        reply = self.fake.call_json(
            stage=stage, prompt=prompt, schema=schema, system=system, max_tokens=max_tokens, label=label
        )
        self.cache.put(CACHE_NAMESPACE, key, {"stage": stage, "reply": reply})
        return copy.deepcopy(reply)

    def forget(self, keys) -> int:
        return sum(1 for key in set(keys) if self.cache.delete(CACHE_NAMESPACE, key))

    @property
    def stages(self) -> list[str]:
        """The stage of every request the model was really asked, in order."""
        return [call["stage"] for call in self.fake.calls]


def no_word_data_quran(session, **_) -> int:
    """Stands in for quran_store.load_local: the QUL files give the verses, with no word data."""
    if session.scalar(select(func.count()).select_from(Verse)):
        return 0
    seed_verses(session, words=False)
    return 1


class QuranAPI:
    """Stands in for quran_store.ensure_range: the API fills what a verse lacks, and nothing more."""

    def __init__(self):
        self.asked: list[tuple[str, str]] = []

    def __call__(self, session, from_key, to_key):
        self.asked.append((from_key, to_key))
        meta = get_meta()
        rows = list(session.scalars(
            select(Verse).where(Verse.idx.between(meta.index(from_key), meta.index(to_key))).order_by(Verse.idx)
        ))
        for verse in rows:
            if not verse.words:
                verse.words = placeholder_words()
            if not verse.text_uthmani:
                verse.text_uthmani = f"[uthmani {verse.verse_key}]"
        return rows


class World:
    """One stored night in the test's folder, and the script run over it."""

    def __init__(self, tmp_path: Path, capsys):
        self.primers = tmp_path / "primers"
        self.review = tmp_path / "review.md"
        self.cache = DiskCache(tmp_path / "cache")
        self.api = QuranAPI()
        self.llm = SavingLLM(self.cache)
        self.qaf = FakeQaf()
        self._capsys = capsys
        self.said = ""

    # -- the night as it was built -------------------------------------------

    def build(self, *, words: bool = False) -> dict[str, dict]:
        """Build the night in a database of its own and write its bundles. Returns them as read back."""
        db.init_engine("sqlite:///:memory:")
        db.create_all()
        with db.session_scope() as session:
            seed_verses(session, words=words)
            primers = build_range(
                session, FROM_KEY, TO_KEY, qaf=FakeQaf(), llm=SavingLLM(self.cache), fetch=False,
            )
            for row in primers.values():
                row.created_at = BUILT
                bundles.write_bundle(session, row)
        return self.bundles()

    def bundles(self) -> dict[str, dict]:
        return {
            language: json.loads(self.path(language).read_text(encoding="utf-8"))
            for language in versions.LANGUAGES
        }

    def contents(self) -> dict[str, dict]:
        return {language: bundle["primer"]["content"] for language, bundle in self.bundles().items()}

    def path(self, language: str) -> Path:
        return self.primers / bundles.bundle_name(FROM_KEY, TO_KEY, language)

    def digests(self) -> dict[str, str]:
        return {language: hashlib.sha256(self.path(language).read_bytes()).hexdigest()
                for language in versions.LANGUAGES}

    def saved_replies(self, stage: str) -> list[Path]:
        return [
            path for path in sorted((self.cache.directory / CACHE_NAMESPACE).glob("*.json"))
            if json.loads(path.read_text(encoding="utf-8")).get("stage") == stage
        ]

    # -- the script -----------------------------------------------------------

    def run(self, *args: str, fake: FakeLLM | None = None, qaf: FakeQaf | None = None) -> int:
        """Run scripts/add_word.py over the night with a fresh stand-in model. Returns its exit code."""
        self.llm = SavingLLM(self.cache, fake)
        self.qaf = qaf if qaf is not None else FakeQaf()
        self._capsys.readouterr()
        code = add_word.main(["--nights", "1", *args])
        self.said = self._capsys.readouterr().out
        return code

    def events(self, kind: str) -> list[EventLog]:
        with db.session_scope() as session:
            return list(session.scalars(select(EventLog).where(EventLog.kind == kind).order_by(EventLog.id)))

    def stored(self, language: str) -> dict:
        with db.session_scope() as session:
            return session.scalar(
                select(Primer).where(Primer.primer_key == current_primer_key(FROM_KEY, TO_KEY, language))
            ).content

    def passage_stored(self, passage_id: str) -> bool:
        with db.session_scope() as session:
            return session.get(Passage, passage_id) is not None


@pytest.fixture()
def world(tmp_path, monkeypatch, capsys):
    """The script's surroundings: a database file, bundles and review list in the test's folder, no key."""
    for name in KEY_SETTINGS:
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("START_WORKER", "0")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'run.db'}")
    reset_settings()
    here = World(tmp_path, capsys)
    monkeypatch.setattr(bundles, "PRIMERS_DIR", here.primers)
    monkeypatch.setattr(generate, "REVIEW_FILE", here.review)
    monkeypatch.setattr(add_word, "ROOT", tmp_path)
    monkeypatch.setattr(quran_store, "load_local", no_word_data_quran)
    monkeypatch.setattr(quran_store, "ensure_range", here.api)
    monkeypatch.setattr(
        add_word.nights, "compute_nights", lambda *a, **k: [nights.Night(1, FROM_KEY, TO_KEY, "preset")]
    )
    monkeypatch.setattr(app_providers, "get_llm", lambda: here.llm)
    monkeypatch.setattr(app_providers, "get_qaf", lambda: here.qaf)
    yield here
    db.session.remove()
    monkeypatch.undo()
    reset_settings()


def other_parts(content: dict) -> dict:
    """A primer's content without the two parts the script may change."""
    return {key: value for key, value in content.items() if key not in add_word.MAY_CHANGE}


def reference_night() -> dict[str, dict]:
    """The same night as a build makes it when the stored Quran has word data from the start."""
    db.init_engine("sqlite:///:memory:")
    db.create_all()
    with db.session_scope() as session:
        seed_verses(session, words=True)
        primers = build_range(session, FROM_KEY, TO_KEY, qaf=FakeQaf(), llm=FakeLLM(), fetch=False)
        return {language: copy.deepcopy(row.content) for language, row in primers.items()}


# --------------------------------------------------------------------------
# The whole flow


def test_a_night_without_its_word_gains_it_and_nothing_else_changes(world):
    before = world.build()
    english_before, urdu_before = (before[lang]["primer"]["content"] for lang in ("en", "ur"))
    assert english_before["word"] is None and urdu_before["word"] is None
    assert {"stage": "word", "note": add_word.SKIPPED_NOTE} in english_before["report"]["notes"]

    assert world.run() == 0
    after = world.bundles()
    english, urdu = (after[lang]["primer"]["content"] for lang in ("en", "ur"))

    # The English primer has its word, with a quote of the pinned dictionary.
    word = english["word"]
    entry = dictionary_passage()
    assert (word["verse_key"], word["position"], word["why"]) == ("2:2", 2, "[why this word]")
    assert word["passage_id"] == entry.id and word["id"].startswith("word-2-2-2-")
    assert word["quote_translation"] == "[quote translation placeholder]"
    # The Urdu primer has the same word, its line translated and its quote translated from the Arabic.
    assert {k: v for k, v in urdu["word"].items() if k not in ("why", "quote_translation")} == {
        k: v for k, v in word.items() if k not in ("why", "quote_translation")
    }
    assert urdu["word"]["why"] == urdu_text(1)  # the only line in its request
    assert urdu["word"]["quote_translation"] == "[urdu quote translation placeholder]"

    # Every other part of both primers is exactly as it was, in the same order.
    for language, content in (("en", english), ("ur", urdu)):
        old = before[language]["primer"]["content"]
        assert other_parts(content) == other_parts(old)
        assert list(content) == list(old)
        assert {k: v for k, v in after[language]["primer"].items() if k != "content"} == {
            k: v for k, v in before[language]["primer"].items() if k != "content"
        }  # the primer key, the model, the stage versions and the build time
    assert after["en"]["primer"]["created_at"] == BUILT_TEXT

    # The bundles carry the dictionary's passage, and the word data the API added for the verses shown.
    assert {p["passage_id"] for p in after["en"]["passages"]} == (
        {p["passage_id"] for p in before["en"]["passages"]} | {entry.id}
    )
    assert {p["passage_id"] for p in after["ur"]["passages"]} == {p["passage_id"] for p in after["en"]["passages"]}
    shown = {v["verse_key"]: v for v in after["en"]["verses"]}
    assert shown["2:2"]["words"] == placeholder_words() and shown["2:2"]["text_uthmani"] == "[uthmani 2:2]"

    # The model was asked for the word, its entry and their translation, and for nothing else,
    # each request under the night's label so the cost report can price it.
    assert world.llm.stages == ["word", "dictionary", "translate", "translate"]
    night = f"{FROM_KEY}-{TO_KEY}"
    assert [call["label"] for call in world.llm.fake.calls] == [f"{night}|en", f"{night}|en", f"{night}|ur", f"{night}|ur"]
    assert [s["book_ids"] for s in world.qaf.searches] == [[get_sources().dictionary_author.book_id]]
    assert world.api.asked == [(FROM_KEY, TO_KEY)]

    # The cost log has a marker after each language's calls, and the review list was written.
    assert [(e.scope, e.data) for e in world.events(costs.BUILT_EVENT)] == [
        ("en", {"label": f"{FROM_KEY}-{TO_KEY}|en", "by": "add_word"}),
        ("ur", {"label": f"{FROM_KEY}-{TO_KEY}|ur", "by": "add_word"}),
    ]
    assert word["id"] in world.review.read_text(encoding="utf-8")
    assert "Word of the night added to 1 night(s): 1." in world.said


def test_the_report_loses_the_skipped_note_and_gains_what_was_done(world):
    before = world.build()
    assert world.run() == 0
    for language in versions.LANGUAGES:
        old = before[language]["primer"]["content"]["report"]
        new = world.contents()[language]["report"]
        word = world.contents()[language]["word"]
        assert new["needs_approval"] == [word["id"]] + old["needs_approval"]
        assert add_word.SKIPPED_NOTE not in [n["note"] for n in new["notes"]]
        assert new["notes"][-1]["stage"] == "word" and "added on" in new["notes"][-1]["note"]
        unchanged = {k: v for k, v in old.items() if k not in ("notes", "needs_approval", "searches")}
        assert {k: new[k] for k in unchanged} == unchanged  # generated_at, model, language and the rest
    assert world.contents()["en"]["report"]["searches"] == {
        **before["en"]["primer"]["content"]["report"]["searches"], "word": 1,
    }
    assert world.contents()["ur"]["report"]["searches"] == before["ur"]["primer"]["content"]["report"]["searches"]


def test_the_word_is_the_one_a_build_would_have_stored(world):
    reference = reference_night()
    world.build()
    assert world.run() == 0
    english, urdu = world.contents()["en"], world.contents()["ur"]
    # The whole English primer is what a build with word data makes, apart from its report.
    assert other_parts(english) == other_parts(reference["en"])
    assert english["word"] == reference["en"]["word"]
    assert english["report"]["needs_approval"] == reference["en"]["report"]["needs_approval"]
    assert english["report"]["searches"] == reference["en"]["report"]["searches"]
    # In Urdu only the word's line differs: a build sends it in one list with every other line.
    assert other_parts(urdu) == other_parts(reference["ur"])
    assert {**urdu["word"], "why": "-"} == {**reference["ur"]["word"], "why": "-"}
    assert reference["ur"]["word"]["why"] == urdu_text(10)
    assert urdu["report"]["needs_approval"] == reference["ur"]["report"]["needs_approval"]


def test_a_second_run_asks_nothing_and_writes_the_same_bundles(world, tmp_path):
    world.build()
    assert world.run() == 0
    written, markers = world.digests(), len(world.events(costs.BUILT_EVENT))
    review = world.review.read_text(encoding="utf-8")
    assert world.run() == 0
    assert world.llm.stages == [] and world.qaf.searches == []
    assert world.digests() == written and len(world.events(costs.BUILT_EVENT)) == markers
    assert world.review.read_text(encoding="utf-8") == review
    assert "has its word already" in world.said and "Word of the night added to 0 night(s)" in world.said

    # Again in a new database, filled from the bundles as the real run's was: still the same bytes.
    db.get_engine().dispose()
    (tmp_path / "run.db").unlink()
    assert world.run() == 0
    assert world.llm.stages == [] and world.qaf.searches == [] and world.digests() == written


def test_a_night_that_has_its_word_is_not_asked_about(world):
    before = world.build(words=True)
    assert before["en"]["primer"]["content"]["word"]
    assert world.run() == 0
    assert world.llm.stages == [] and world.qaf.searches == []
    assert "has its word already" in world.said
    after = world.bundles()
    for language in versions.LANGUAGES:
        # Written again with what the API added for the verses shown, and nothing else changed.
        assert after[language]["primer"] == before[language]["primer"]
        assert after[language]["passages"] == before[language]["passages"]
        assert all(v.get("text_uthmani") for v in after[language]["verses"])
    assert world.events(costs.BUILT_EVENT) == []


def test_a_missing_saved_outline_leaves_the_night_alone_and_asks_nothing(world):
    world.build()
    written = world.digests()
    for path in world.saved_replies("outline"):
        path.unlink()
    assert world.run() == 1
    assert "its outline is not among the saved replies: left alone" in world.said
    assert world.llm.stages == [] and world.qaf.searches == []
    assert world.digests() == written
    assert world.stored("en")["word"] is None and world.events(costs.BUILT_EVENT) == []


def test_a_saved_outline_that_differs_leaves_the_night_alone_and_asks_nothing(world):
    world.build()
    written = world.digests()
    (path,) = world.saved_replies("outline")
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved["reply"]["themes"][1]["title"] = "[another title]"
    path.write_text(json.dumps(saved), encoding="utf-8")
    assert world.run() == 1
    assert "the saved outline is not the stored one (theme 2): left alone" in world.said
    assert world.llm.stages == [] and world.qaf.searches == []
    assert world.digests() == written and world.stored("en")["word"] is None


def test_a_translation_that_fails_leaves_that_language_without_the_word(world):
    before = world.build()
    assert world.run(fake=FakeLLM(strings=WRONG_IDS)) == 1
    assert "ur: its line could not be translated" in world.said
    english, urdu = world.contents()["en"], world.contents()["ur"]
    assert english["word"]["verse_key"] == "2:2"
    assert urdu == before["ur"]["primer"]["content"]  # not one character changed
    assert world.stored("ur") == urdu and world.stored("en") == english
    assert [e.scope for e in world.events(costs.BUILT_EVENT)] == ["en"]


def test_a_failed_translation_is_asked_for_afresh_on_the_next_run(world):
    """A failed build forgets the replies it used (app/pipeline/replies.py); so does a failed translation here."""
    world.build()
    assert world.run(fake=FakeLLM(strings=WRONG_IDS)) == 1
    assert world.run() == 0
    assert world.llm.stages == ["translate", "translate"]  # its line and its quote, asked again
    assert world.contents()["ur"]["word"]["why"] == urdu_text(1)
    assert "has its word already" in world.said and "ur: word added" in world.said


def test_a_quote_whose_translation_fails_leaves_the_word_without_it_as_a_build_does(world):
    before = world.build()
    assert world.run(fake=FakeLLM(quote_translation=[LLMError("[no reply]")])) == 0
    english, urdu = world.contents()["en"], world.contents()["ur"]
    # As translate._drop_quote leaves a word: its place and its line, without the quote.
    assert urdu["word"] == {"verse_key": "2:2", "position": 2, "why": urdu_text(1)}
    assert urdu["report"]["needs_approval"] == before["ur"]["primer"]["content"]["report"]["needs_approval"]
    assert english["word"]["id"] in english["report"]["needs_approval"]
    assert any(d["stage"] == "translate" and d["item"] == english["word"]["id"] for d in urdu["report"]["dropped"])
    assert dictionary_passage().id not in {p["passage_id"] for p in world.bundles()["ur"]["passages"]}


def test_a_primer_that_fails_its_checks_is_not_saved(world, monkeypatch):
    world.build()
    written = world.digests()
    real = checks.content_problems

    def refuse_a_word(content, *args, **kwargs):
        found = real(content, *args, **kwargs)
        return found + ["[a fault the test puts in]"] if content.get("word") else found

    monkeypatch.setattr(checks, "content_problems", refuse_a_word)
    assert world.run() == 1
    assert "the primer with its word failed the checks: [a fault the test puts in]" in world.said
    assert world.digests() == written  # no bundle written again
    assert world.stored("en")["word"] is None and world.stored("ur")["word"] is None
    assert not world.passage_stored(dictionary_passage().id)  # the quoted passage went with it
    assert world.events(costs.BUILT_EVENT) == []
    assert world.llm.stages == ["word", "dictionary"]  # the translation was never asked for

    # Its replies are forgotten, as a failed build's are: the next run asks for the word again.
    # The saved outline the night was matched against is never among them.
    assert len(world.saved_replies("outline")) == 1 and world.saved_replies("word") == []
    monkeypatch.setattr(checks, "content_problems", real)
    assert world.run() == 0
    assert world.llm.stages == ["word", "dictionary", "translate", "translate"]
    assert world.contents()["en"]["word"]["verse_key"] == "2:2"


def test_a_translated_primer_that_fails_its_checks_is_not_saved(world, monkeypatch):
    before = world.build()
    real = checks.content_problems

    def refuse_an_urdu_word(content, *args, **kwargs):
        found = real(content, *args, **kwargs)
        urdu_word = content.get("word") and kwargs.get("language") == "ur"
        return found + ["[a fault the test puts in]"] if urdu_word else found

    monkeypatch.setattr(checks, "content_problems", refuse_an_urdu_word)
    assert world.run() == 1
    assert "ur: the translated primer with its word failed the checks: [a fault the test puts in]" in world.said
    assert world.contents()["ur"] == before["ur"]["primer"]["content"]
    assert world.contents()["en"]["word"]["verse_key"] == "2:2"
    assert [e.scope for e in world.events(costs.BUILT_EVENT)] == ["en"]

    monkeypatch.setattr(checks, "content_problems", real)
    assert world.run() == 0
    assert world.llm.stages == ["translate", "translate"]  # asked afresh, not served what failed
    assert world.contents()["ur"]["word"]["why"] == urdu_text(1)


def test_a_night_whose_word_is_not_chosen_is_left_alone(world):
    world.build()
    written = world.digests()
    end_mark = {"verse_key": "2:2", "position": 4, "why": "[why]"}  # the verse-end mark, twice
    assert world.run(fake=FakeLLM(word=[end_mark])) == 1
    assert "en: no word was chosen" in world.said
    assert world.digests() == written and world.stored("en")["word"] is None
    assert world.llm.stages == ["word", "word"] and world.qaf.searches == []


def test_the_weekly_qaf_stop_stops_the_run_and_writes_no_bundle(world):
    world.build()
    written = world.digests()
    stop = FakeQaf(error=QafBudgetReached("2,000 searches this week"))
    assert world.run(qaf=stop) == 1
    assert "STOPPED" in world.said and "Nothing more was added" in world.said
    assert world.digests() == written and world.stored("en")["word"] is None
    assert world.llm.stages == ["word"]


def test_a_dry_run_asks_nothing_and_writes_no_bundle(world):
    world.build()
    written = world.digests()
    assert world.run("--dry-run") == 0
    assert "outline: saved, and the stored one. Candidate verses with word data: 0" in world.said
    assert world.llm.stages == [] and world.qaf.searches == [] and world.api.asked == []
    assert world.digests() == written and not world.review.exists()
    assert world.stored("en")["word"] is None and world.events(costs.BUILT_EVENT) == []


def test_a_dry_run_names_a_night_whose_outline_is_not_saved(world):
    world.build()
    for path in world.saved_replies("outline"):
        path.unlink()
    assert world.run("--dry-run") == 1
    assert "its outline is not among the saved replies" in world.said
    assert world.llm.stages == []


# --------------------------------------------------------------------------
# The pieces


def _outline() -> dict:
    """An outline as Prompt 1 returns it, with a transliteration's marks on some letters."""
    return {
        "summary": "[summary ā placeholder]\n\n[second paragraph]",
        "themes": [
            {"title": "[title Ḥ]", "from_key": "1:1", "to_key": "1:7", "gist": "[gist ū]"},
            {"title": "[title 2]", "from_key": "2:1", "to_key": "2:5", "gist": "[gist 2]"},
        ],
        "listen_for": [
            {"verse_key": "1:5", "why": "[why ʿ1]"},
            {"verse_key": "2:2", "why": "[why 2]"},
        ],
    }


def _stored_from(plan: dict) -> dict:
    """The content a build stores from that outline: its lines in plain spelling, quotes beside them."""
    return {
        "summary": add_word.plain_latin(plan["summary"]),
        "themes": [
            {**t, "title": add_word.plain_latin(t["title"]), "gist": add_word.plain_latin(t["gist"]), "deeper": []}
            for t in plan["themes"]
        ],
        "listen_for": [{**i, "why": add_word.plain_latin(i["why"])} for i in plan["listen_for"]],
        "word": None,
    }


def test_the_same_outline_in_plain_spelling_is_the_stored_one():
    plan = _outline()
    stored = _stored_from(plan)
    assert stored["summary"] != plan["summary"] and stored["listen_for"][0]["why"] == "[why '1]"
    assert add_word.outline_differences(plan, stored) == []


@pytest.mark.parametrize(
    "change, named",
    [
        (lambda c: c.update(summary="[another summary]"), ["the summary"]),
        (lambda c: c["themes"].pop(), ["the number of themes"]),
        (lambda c: c["themes"][0].update(title="[another title]"), ["theme 1"]),
        (lambda c: c["themes"][1].update(gist="[another gist]"), ["theme 2"]),
        (lambda c: c["themes"][0].update(to_key="1:6"), ["theme 1"]),
        (lambda c: c["themes"][1].update(from_key="2:2"), ["theme 2"]),
        (lambda c: c["listen_for"].append({"verse_key": "2:5", "why": "[why 3]"}),
         ["the number of verses to listen for"]),
        (lambda c: c["listen_for"][1].update(verse_key="2:3"), ["verse to listen for 2"]),
        (lambda c: c["listen_for"][0].update(why="[another why]"), ["verse to listen for 1"]),
        (lambda c: (c.update(summary="[x]"), c["themes"][1].update(title="[y]")), ["the summary", "theme 2"]),
    ],
)
def test_each_way_a_saved_outline_can_differ_is_named(change, named):
    plan = _outline()
    stored = _stored_from(plan)
    change(stored)
    assert add_word.outline_differences(plan, stored) == named


def _stored_report() -> dict:
    return {
        "failed_checks": [{"stage": "outline", "item": "outline", "attempt": 1, "problems": ["[a problem]"]}],
        "dropped": [{"stage": "lesson", "item": "1:5", "reason": "[a reason]"}],
        "term_hits": [],
        "notes": [
            {"stage": "outline", "note": "[an outline note]"},
            {"stage": "word", "note": add_word.SKIPPED_NOTE},
            {"stage": "word", "note": "[another note of the word stage]"},
            {"stage": "occasions", "note": add_word.SKIPPED_NOTE},
        ],
        "searches": {"lesson": 1, "deeper": 5, "occasions": 3},
        "generated_at": "2026-12-11T01:02:03+00:00",
        "language": "en",
        "model": "[the model of the build]",
        "lesson_query_style": "verse",
        "needs_approval": ["occasion-1-5-00000000"],
    }


def test_the_merged_report_swaps_the_skipped_note_for_what_this_run_did():
    stored = _stored_report()
    kept = copy.deepcopy(stored)
    new = Report()
    new.searches["word"] = 1
    new.drop("dictionary", "2:2 word 2", "[not about the subject]", passage_id="[p]")
    new.failed("word", "word of the night", ["[a fault]"], 1)
    new.note("dictionary", "[a long quote was kept]")
    new.term_hit("dictionary", "2:2 word 2", "[p]", [1], ["[code]"])
    approvals = ["word-2-2-2-00000000", "occasion-1-5-00000000"]
    merged = add_word.merged_report(stored, new, "[what this run did]", approvals)

    assert stored == kept  # the stored report is not changed in place
    assert merged["notes"] == [
        {"stage": "outline", "note": "[an outline note]"},
        {"stage": "word", "note": "[another note of the word stage]"},
        {"stage": "occasions", "note": add_word.SKIPPED_NOTE},  # only the word stage's own note goes
        {"stage": "dictionary", "note": "[a long quote was kept]"},
        {"stage": "word", "note": "[what this run did]"},
    ]
    assert merged["searches"] == {"lesson": 1, "deeper": 5, "occasions": 3, "word": 1}
    assert merged["needs_approval"] == approvals
    assert merged["dropped"] == stored["dropped"] + new.dropped
    assert merged["failed_checks"] == stored["failed_checks"] + new.failed_checks
    assert merged["term_hits"] == new.term_hits
    for name in ("generated_at", "language", "model", "lesson_query_style"):
        assert merged[name] == stored[name]
    assert set(merged) == set(stored)


def test_a_search_count_is_added_to_the_one_stored():
    merged = add_word.merged_report({"searches": {"word": 1}}, _report_with_search(), "[note]", [])
    assert merged["searches"] == {"word": 2}
    assert add_word.merged_report(None, Report(), "[note]", [])["notes"] == [{"stage": "word", "note": "[note]"}]


def _report_with_search() -> Report:
    report = Report()
    report.searches["word"] = 1
    return report


def test_only_the_word_and_the_report_may_differ():
    before = {"summary": "[s]", "themes": [{"title": "[t]", "deeper": []}], "word": None, "report": {"notes": []}}
    after = copy.deepcopy(before)
    after["word"] = {"verse_key": "2:2", "position": 2, "why": "[why]"}
    after["report"]["notes"].append({"stage": "word", "note": "[n]"})
    assert add_word.unchanged_elsewhere(before, after)
    for change in (
        lambda c: c.update(summary="[another]"),
        lambda c: c["themes"][0]["deeper"].append({"id": "[q]"}),
        lambda c: c.update(detail={"sections": []}),
        lambda c: c.pop("summary"),
    ):
        changed = copy.deepcopy(after)
        change(changed)
        assert not add_word.unchanged_elsewhere(before, changed)


def test_save_checked_refuses_a_change_to_another_part_and_stores_nothing(session):
    seed_verses(session, words=False)
    row = build_range(session, FROM_KEY, TO_KEY, qaf=FakeQaf(), llm=FakeLLM(), fetch=False, languages=("en",))["en"]
    stored = copy.deepcopy(row.content)
    markers = session.scalar(select(func.count()).select_from(EventLog).where(EventLog.kind == costs.BUILT_EVENT))
    changed = copy.deepcopy(stored)
    changed["summary"] += " [changed]"
    problems = add_word.save_checked(session, row, changed, "en", get_sources())
    assert problems == ["a part other than the word and the report would change"]
    session.flush()
    assert row.content == stored
    assert session.scalar(
        select(func.count()).select_from(EventLog).where(EventLog.kind == costs.BUILT_EVENT)
    ) == markers


SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string"}},
    "required": ["title"],
    "additionalProperties": False,
}


def test_saved_replies_hands_back_what_the_real_client_saved_and_asks_nothing(tmp_path):
    client = FakeAnthropic(['{"title": "[saved title]"}'])
    llm = AnthropicLLM(
        api_key="sk-ant-test-key-never-real", model="claude-sonnet-5-5", cache=DiskCache(tmp_path / "cache"),
        client=client, log_event=lambda *args: True,
    )
    request = {"stage": "outline", "prompt": "[prompt]", "schema": SCHEMA, "system": "[system]", "max_tokens": 12000}
    assert llm.call_json(**request, label="[a night]|en") == {"title": "[saved title]"}
    assert len(client.calls) == 1

    saved = add_word.SavedReplies(llm)
    assert saved.call_json(**request, label="[any label]") == {"title": "[saved title]"}
    for other in ({"prompt": "[another prompt]"}, {"max_tokens": 4096}, {"stage": "lesson"}, {"system": None}):
        with pytest.raises(LLMError, match="no saved reply"):
            saved.call_json(**{**request, **other})
    assert len(client.calls) == 1  # nothing was asked


def test_saved_replies_from_a_client_that_keeps_none_raise_and_ask_nothing():
    client = FakeAnthropic([])
    llm = AnthropicLLM(api_key="sk-ant-test-key-never-real", model="claude-sonnet-5-5", client=client,
                       log_event=lambda *args: True)
    with pytest.raises(LLMError):
        add_word.SavedReplies(llm).call_json(stage="outline", prompt="[prompt]", schema=SCHEMA)
    assert client.calls == []


class Recorder:
    model = "[model]"

    def __init__(self):
        self.calls: list[dict] = []

    def call_json(self, **request):
        self.calls.append(request)
        return {"answered": request["stage"]}


def test_only_the_named_stages_reach_the_model():
    inner = Recorder()
    only = add_word.OnlyStages(inner, add_word.ENGLISH_STAGES)
    request = {"prompt": "[prompt]", "schema": SCHEMA, "system": "[system]", "max_tokens": 6000, "label": "[l]"}
    assert only.call_json(stage="dictionary", **request) == {"answered": "dictionary"}
    assert inner.calls == [{"stage": "dictionary", **request}]
    for stage in ("outline", "lesson", "deeper", "occasions", "duas", "detail", "quiz", "translate"):
        with pytest.raises(LLMError, match="not one this script may ask for"):
            only.call_json(stage=stage, **request)
    assert len(inner.calls) == 1
    assert add_word.ENGLISH_STAGES == {"word", "dictionary"} and add_word.TRANSLATION_STAGES == {"translate"}
    assert (add_word.ENGLISH_STAGES | add_word.TRANSLATION_STAGES) <= set(versions.STAGE_VERSIONS)


def test_a_primer_keeps_the_build_time_of_its_bundle_and_only_that(tmp_path, monkeypatch):
    monkeypatch.setattr(bundles, "PRIMERS_DIR", tmp_path)
    today = datetime(2026, 12, 12, 9, 0, 0)

    def row(key="[key]") -> Primer:
        return Primer(primer_key=key, from_key=FROM_KEY, to_key=TO_KEY, language="en", created_at=today)

    path = tmp_path / bundles.bundle_name(FROM_KEY, TO_KEY, "en")

    def kept(bundle_text: str | None) -> datetime:
        if bundle_text is not None:
            path.write_text(bundle_text, encoding="utf-8")
        primer = row()
        add_word.keep_build_time(primer)
        return primer.created_at

    assert kept(None) == today  # no bundle yet
    assert kept(json.dumps({"primer": {"primer_key": "[key]", "created_at": BUILT_TEXT}})) == BUILT
    # The bundle is another primer's (a stage version was raised since): its time is not this one's.
    assert kept(json.dumps({"primer": {"primer_key": "[another key]", "created_at": BUILT_TEXT}})) == today
    assert kept(json.dumps({"primer": {"primer_key": "[key]"}})) == today
    assert kept("{not json") == today


def test_the_markers_this_script_writes_leave_an_english_night_priced_whole():
    """The word's calls come after the build's marker, so they count as their own build of their own stages."""
    start = datetime(2026, 12, 11, tzinfo=timezone.utc)
    label = f"{FROM_KEY}-{TO_KEY}"

    def call(minute, stage, tokens, language="en"):
        return SimpleNamespace(scope=stage, created_at=start + timedelta(minutes=minute), data={
            "label": f"{label}|{language}", "model": "claude-sonnet-5-5", "input_tokens": tokens, "output_tokens": 0,
        })

    def marker(minute, language="en", **extra):
        return SimpleNamespace(kind=costs.BUILT_EVENT, created_at=start + timedelta(minutes=minute),
                               data={"label": f"{label}|{language}", **extra})

    calls = [
        call(1, "outline", 1000), call(2, "lesson", 500), call(3, "translate", 800, "ur"),  # the build
        call(60, "word", 300), call(61, "dictionary", 400), call(62, "translate", 100, "ur"),  # add_word.py
    ]
    ends = costs.build_ends([marker(5), marker(6, "ur"), marker(61.5, by="add_word"), marker(63, "ur", by="add_word")])
    fresh = costs.fresh_builds(calls, ends)
    english = fresh[(label, "en")]
    assert {stage: usage.input_tokens for stage, usage in english.items()} == {
        "outline": 1000, "lesson": 500, "word": 300, "dictionary": 400,
    }
    # In Urdu the translation stage is priced from its fullest build, the first one: what a fresh
    # build would add for the word's line and quote (here 100 tokens) is not counted.
    assert fresh[(label, "ur")]["translate"].input_tokens == 800

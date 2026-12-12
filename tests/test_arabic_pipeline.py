"""Arabic primers (12 Dec 2026): written, checked, stored, shipped and loaded beside English and Urdu.

Qasim asked for Arabic as the language beside English, with Urdu still on
offer. An Arabic primer is translated from the English one. Its book quotes
are shown as the books write them (no translation), its own lines are plain
Arabic without vowel marks, and none of them may repeat the Quran's own
wording. No Quran text appears here: the stored "Quran" of these tests is
placeholders and everyday Arabic sentences (tests/helpers_pipeline.py).
"""

from __future__ import annotations

import hashlib
import json
import pytest
from sqlalchemy import select

from app import generation, versions
from app.config import DATA_DIR
from app.models import Primer
from app.pipeline import build_range, bundles, checks, current_primer_key, prompts, review, translate, wording
from app.pipeline.build import QURAN_ARABIC_NAME, cited_name, other_translations, load_range
from app.pipeline.errors import PipelineError
from app.pipeline.keys import pinned_author_set
from app.sources import NO_TRANSLATION, get_sources
from tests.helpers_pipeline import (
    FROM_KEY,
    NEUTRAL_VERSES,
    QUIZ_SPANS,
    TO_KEY,
    FakeLLM,
    FakeQaf,
    seed_verses,
    strings_reply,
    verse_text,
)

#: Four words in a row of the stand-in verse 1:5 ("a new book on the table"), and three of them.
FOUR_WORDS = " ".join(NEUTRAL_VERSES["1:5"].split()[1:5])
THREE_WORDS = " ".join(NEUTRAL_VERSES["1:5"].split()[1:4])


@pytest.fixture()
def seeded(session):
    seed_verses(session)
    return session


def build(session, llm=None, **options):
    llm = llm if llm is not None else FakeLLM()
    primers = build_range(session, FROM_KEY, TO_KEY, qaf=FakeQaf(), llm=llm, fetch=False, **options)
    return primers, llm


def arabic_calls(llm, kind: str) -> list[dict]:
    return [call for call in llm.calls if call["kind"] == kind and call["label"].endswith("|ar")]


# -- languages and keys ---------------------------------------------------------


def test_arabic_is_the_third_primer_language_and_english_is_still_the_source():
    assert versions.LANGUAGES == ("en", "ur", "ar")
    assert versions.SOURCE_LANGUAGE == "en"


def test_every_shipped_bundle_keeps_its_key_and_the_shared_stage_string_is_unchanged():
    shipped = sorted((DATA_DIR / "primers").glob("*.json"))
    assert len(shipped) >= 60
    for path in shipped:
        raw = json.loads(path.read_text(encoding="utf-8"))["primer"]
        assert raw["primer_key"] == current_primer_key(raw["from_key"], raw["to_key"], raw["language"]), path.name
        if raw["language"] in ("en", "ur"):
            assert raw["stage_versions"] == versions.stage_versions_string() == versions.primer_stage_versions(raw["language"])


def test_an_arabic_key_carries_a_version_of_its_own_and_its_stage_string_fits_the_column():
    from app.models import Primer as Row

    width = Row.__table__.c.stage_versions.type.length
    arabic = versions.primer_stage_versions("ar")
    assert arabic.startswith(versions.stage_versions_string() + ".")
    assert arabic.endswith("arabic1")
    assert len(versions.stage_versions_string()) <= len(arabic) <= width
    keys = {language: current_primer_key(FROM_KEY, TO_KEY, language) for language in versions.LANGUAGES}
    assert len(set(keys.values())) == 3
    assert keys["ar"] == versions.primer_key(
        FROM_KEY, TO_KEY, "ar", 0, pinned_author_set(), arabic
    )


# -- sources ----------------------------------------------------------------------


def test_arabic_names_no_translation_beside_the_verse():
    sources = get_sources()
    entry = sources.raw["translations"]["ar"]
    assert entry["id"] == NO_TRANSLATION == 0 and entry["confirmed"] is False
    assert "Qasim" in entry["note"] and "12 Dec 2026" in entry["note"] and "Muyassar" in entry["note"]
    assert sources.translation_id("ar") == 0  # what the key carries
    assert sources.verse_translation("ar") is None  # what is loaded, fetched or cited: nothing
    assert sources.verse_translation("ur").id == 183 and sources.verse_translation("en").id == 193


def test_the_english_quiz_is_still_read_beside_urdu_alone(seeded):
    data = load_range(seeded, FROM_KEY, TO_KEY, get_sources(), fetch=False)
    found = other_translations(seeded, data, get_sources())
    assert [name for name, _ in found] == ["Bayan-ul-Quran"]


# -- prompts ------------------------------------------------------------------------

#: sha256 of each English and Urdu prompt below as commit cb3b7cb made them,
#: before Arabic. A change here would orphan every saved reply for them.
_PROMPTS_BEFORE = {
    "strings_en": "f2376de4b0d44d23341eec4c31b29733872964c4ec83dec20e31820b99059af3",
    "part_detail_en": "a7bff48020cd98fa59f96ed7ab2d48aad855c71f25175cbe8b0fa8302ad7e670",
    "part_quiz_en": "632314f04a7c7becaf9b6f31cdcfdd05931bdd80ffd1279b900953edbba47e88",
    "quote_en": "79c08770f2f297124cca51625776f7fbe6611c337992604a8adc438e801330e0",
    "strings_ur": "c392c8a8fa94a845c0e46c209c369dc03b452f5ea428f2eeceb21d705250aaca",
    "part_detail_ur": "f2d7292425d447577651638de489aaa91aad8f7c69694d1add9a8178b0c777f8",
    "part_quiz_ur": "6ec3d9e386e43d979f0c99b4f58a950ebb04947502dcfb3a5fc04c30d73605fd",
    "quote_ur": "22930f6f5a80db33c6aba8d7d2f07aae0eacdb68c0bc147b517e401db9f02a0b",
}


def test_the_english_and_urdu_prompts_are_byte_for_byte_as_they_were():
    items = [{"id": "summary", "text": "One. Two."}, {"id": "theme.1.title", "text": "A title"}]
    made = {}
    for language in ("en", "ur"):
        made[f"strings_{language}"] = prompts.strings_prompt(language, items)
        for part in ("detail", "quiz"):
            made[f"part_{part}_{language}"] = prompts.part_strings_prompt(part, language, items)
        made[f"quote_{language}"] = prompts.quote_translation_prompt(
            language, "Book", "Author", "[arabic quote]", "[english]"
        )
    assert {k: hashlib.sha256(v.encode("utf-8")).hexdigest() for k, v in made.items()} == _PROMPTS_BEFORE


def test_the_arabic_prompts_carry_arabic_rules_and_no_urdu_ones():
    items = [{"id": "summary", "text": "One."}]
    for prompt in (
        prompts.strings_prompt("ar", items),
        prompts.part_strings_prompt("detail", "ar", items),
        prompts.part_strings_prompt("quiz", "ar", items),
    ):
        assert "from English into Arabic" in prompt
        assert "Write none of the Quran's own words" in prompt and "no vowel marks" in prompt
        assert "In Urdu" not in prompt
    assert "Western" in prompts.strings_prompt("ar", items)
    assert "translated here" not in prompts.PROMPT_10_ARABIC
    assert prompts.quiz_check_prompt(QURAN_ARABIC_NAME, [], []).startswith(
        prompts.fill(prompts.PROMPT_10_ARABIC, others="", questions="", reading="")[:120]
    )


# -- the Quran's own wording -----------------------------------------------------------

#: Everyday Arabic standing in for stored Quran text: "the man said that the school is
#: very big", written with vowel marks the way a mushaf writes every word.
_MARKED = "قَالَ الرَّجُلُ إِنَّ المَدْرَسَةَ كَبِيرَةٌ جِدًّا"


def test_four_words_in_a_row_of_the_stored_text_are_refused_and_three_are_not():
    quran = wording.QuranWording([("1:5", NEUTRAL_VERSES["1:5"]), ("2:2", NEUTRAL_VERSES["2:2"])])
    found = quran.problem(f"نص {FOUR_WORDS} نص")
    assert found and "words 2 to 5" in found and "verse 1:5" in found
    assert quran.problem(f"نص {THREE_WORDS} نص") is None
    # The reason names the verse and the places, never the words themselves.
    assert not any(word in found for word in FOUR_WORDS.split())


def test_the_words_are_compared_by_their_letters_alone():
    quran = wording.QuranWording([("9:1", _MARKED)])
    # No vowel marks, another alef, a plain ha for the ta marbuta, a stretched letter.
    plain = "قال الرجل ان المدرسه"
    assert quran.problem(plain)
    assert quran.problem("قـال الرجل أن المدرسة")
    assert quran.problem("قال الرجل ان") is None
    assert quran.problem("قال المعلم ان المدرسه") is None


def test_a_run_may_go_on_from_one_verse_into_the_next():
    quran = wording.QuranWording([("1:5", NEUTRAL_VERSES["1:5"]), ("2:2", NEUTRAL_VERSES["2:2"])])
    end_and_start = " ".join(NEUTRAL_VERSES["1:5"].split()[-2:] + NEUTRAL_VERSES["2:2"].split()[:2])
    assert "verse 1:5" in quran.problem(end_and_start)


def test_the_same_verses_in_a_second_script_are_read_as_a_line_of_their_own():
    quran = wording.QuranWording([("9:1", "قال الرجل"), ("9:2", "ان المدرسه"), ("9:1", _MARKED)])
    assert quran.problem("قال الرجل ان المدرسه")  # first script, across two verses
    assert quran.problem("الرجل ان المدرسه كبيره")  # second script


# -- building an Arabic primer -------------------------------------------------------------


def test_a_full_run_writes_arabic_beside_english_and_urdu(seeded):
    primers, llm = build(seeded)
    assert set(primers) == {"en", "ur", "ar"}
    english, arabic = primers["en"].content, primers["ar"].content
    row = primers["ar"]
    assert row.primer_key == current_primer_key(FROM_KEY, TO_KEY, "ar")
    assert row.translation_id == 0 and row.stage_versions == versions.primer_stage_versions("ar")

    # The same shape and ids as the English primer, its strings translated.
    assert [k for k in arabic if k != "report"] == [k for k in english if k != "report"]
    assert [(t["from_key"], t["to_key"]) for t in arabic["themes"]] == [
        (t["from_key"], t["to_key"]) for t in english["themes"]
    ]
    assert arabic["duas"] == english["duas"] and arabic["new_surahs"] == english["new_surahs"]
    assert arabic["report"]["language"] == "ar" and arabic["report"]["translated_from"] == "en"

    # Each book quote keeps its id, passage and sentences, and carries no translation.
    ours = list(checks.iter_quotes(arabic))
    theirs = list(checks.iter_quotes(english))
    assert ours and len(ours) == len(theirs)
    for (kind, quote, _), (their_kind, their_quote, _) in zip(ours, theirs):
        assert kind == their_kind
        assert {k: quote[k] for k in ("id", "passage_id", "sentences")} == {
            k: their_quote[k] for k in ("id", "passage_id", "sentences")
        }
        assert "quote_translation" not in quote
    assert arabic_calls(llm, "quote_translation") == []  # Prompt 7 is not asked in Arabic
    assert len(arabic_calls(llm, "strings")) == 1
    assert "from English into Arabic" in arabic_calls(llm, "strings")[0]["prompt"]

    # Both optional parts, translated and checked like Urdu's.
    assert arabic["detail"] and arabic["quiz"]
    assert [q["id"] for q in arabic["quiz"]] == [q["id"] for q in english["quiz"]][: len(arabic["quiz"])]
    from app.models import Passage

    sentences = {quote["passage_id"]: list(seeded.get(Passage, quote["passage_id"]).sentences) for _, quote, _ in ours}
    assert checks.content_problems(arabic, sentences, language="ar") == []


def test_the_arabic_quiz_is_checked_against_the_verses_own_arabic(seeded):
    _, llm = build(seeded)
    checks_ar = arabic_calls(llm, "quiz_check")
    assert len(checks_ar) == 1
    prompt = checks_ar[0]["prompt"]
    assert "in the Quran's own Arabic, as the app stores it." in prompt
    cited = [key for span in QUIZ_SPANS for key in (span[0],)]
    assert all(f"{key}|{verse_text(key)}" in prompt for key in cited)
    assert "[ur translation" not in prompt and "[en translation" not in prompt
    assert cited_name("ar") == QURAN_ARABIC_NAME and cited_name("ur") == "Bayan-ul-Quran"


def test_arabic_alone_is_built_from_the_stored_english_primer(seeded):
    first, _ = build(seeded, languages=("en",))
    english_id = first["en"].id
    primers, llm = build(seeded, languages=("ar",))
    assert set(primers) == {"ar"}
    assert llm.count("outline") == 0 and llm.count("quote") == 0  # English was not built again
    assert seeded.scalar(select(Primer).where(Primer.language == "en")).id == english_id
    assert seeded.scalar(select(Primer).where(Primer.language == "ur")) is None


def _arabic_strings(*bad_ids_by_reply):
    """Prompt 3 replies: in reply n, the ids named repeat four words of verse 1:5."""
    calls = {"n": 0}

    def reply(prompt):
        made = strings_reply(prompt)
        if "into Arabic" not in prompt:
            return made
        bad = bad_ids_by_reply[min(calls["n"], len(bad_ids_by_reply) - 1)]
        calls["n"] += 1
        for entry in made:
            if entry["id"] in bad:
                entry["text"] = f"[نص] {FOUR_WORDS}"
        return made

    return reply


def test_an_arabic_line_that_repeats_the_quran_is_asked_for_again_with_the_place_named(seeded):
    llm = FakeLLM(strings=_arabic_strings({"theme.1.gist"}, set()))
    primers, _ = build(seeded, llm=llm)
    asked = arabic_calls(llm, "strings")
    assert len(asked) == 2
    assert "repeat the wording of the Quran" in asked[1]["prompt"] and "verse 1:5" in asked[1]["prompt"]
    assert FOUR_WORDS not in json.dumps(primers["ar"].content, ensure_ascii=False)
    # The reason stored in the report names no word of the verse.
    assert FOUR_WORDS.split()[0] not in json.dumps(primers["ar"].content["report"], ensure_ascii=False)


def test_each_arabic_string_is_taken_from_a_reply_in_which_it_passed(seeded):
    llm = FakeLLM(strings=_arabic_strings({"theme.1.gist"}, {"theme.2.gist"}))
    primers, _ = build(seeded, llm=llm)
    content = json.dumps(primers["ar"].content, ensure_ascii=False)
    assert FOUR_WORDS not in content
    assert any("neither reply passed as a whole" in note.get("note", "") for note in primers["ar"].content["report"]["notes"])


def test_an_arabic_string_that_repeats_the_quran_twice_fails_the_arabic_primer_alone(seeded):
    llm = FakeLLM(strings=_arabic_strings({"listen.1.why"}))
    with pytest.raises(PipelineError, match="repeat the Quran's wording"):
        build(seeded, llm=llm)
    assert {p.language for p in seeded.scalars(select(Primer))} == {"en", "ur"}


def test_vowel_marks_in_an_arabic_string_are_never_kept(seeded):
    def strings(prompt):
        made = strings_reply(prompt)
        if "into Arabic" in prompt:
            made[1]["text"] = "[نص] " + _MARKED
        return made

    with pytest.raises(PipelineError, match="written like Quran text"):
        build(seeded, llm=FakeLLM(strings=strings))


def test_three_words_of_the_quran_in_a_row_are_kept(seeded):
    def strings(prompt):
        made = strings_reply(prompt)
        if "into Arabic" in prompt:
            made[1]["text"] = f"[نص] {THREE_WORDS}"
        return made

    llm = FakeLLM(strings=strings)
    primers, _ = build(seeded, llm=llm)
    assert len(arabic_calls(llm, "strings")) == 1
    assert THREE_WORDS in primers["ar"].content["themes"][0]["title"]


def test_a_paragraph_of_the_summary_that_repeats_the_quran_is_listed_by_the_arabic_check():
    quran = wording.QuranWording([("1:5", NEUTRAL_VERSES["1:5"])])
    found = translate.own_words_problems(
        [("section 1", f"[نص] {FOUR_WORDS}", False), ("section 2", "[نص]", False)], "ar", quran
    )
    assert len(found) == 1 and found[0].startswith("section 1: words 2 to 5")


# -- the last check on a stored Arabic primer -------------------------------------------------


def _arabic_content(seeded):
    primers, _ = build(seeded)
    from app.models import Passage

    content = primers["ar"].content
    sentences = {q["passage_id"]: list(seeded.get(Passage, q["passage_id"]).sentences)
                 for _, q, _ in checks.iter_quotes(content)}
    return content, sentences


def test_a_stored_arabic_primer_may_not_carry_a_quote_translation(seeded):
    content, sentences = _arabic_content(seeded)
    _, quote, _ = next(iter(checks.iter_quotes(content)))
    quote["quote_translation"] = "[ترجمة]"
    assert any("carries no translation of a quote" in p for p in checks.content_problems(content, sentences, language="ar"))


def test_a_stored_arabic_primer_holds_no_vowelled_word_and_names_no_verse_by_number(seeded):
    content, sentences = _arabic_content(seeded)
    content["summary"] = _MARKED
    assert any("written the way Quran text is" in p for p in checks.content_problems(content, sentences, language="ar"))
    assert checks.model_text_problem("[نص] الآية 5", "ar").startswith("it names a verse")
    assert checks.model_text_problem("[نص] الآية 5", "ur") is None  # Urdu is held to its own words
    assert checks.model_text_problem("abc", "ar") == "write every word in Arabic script; leave none in Latin letters"
    assert checks.model_text_problem("abc", "ur") == "write every word in Urdu script; leave none in Latin letters"


def test_the_english_and_urdu_schemas_still_require_a_quote_translation():
    for language in ("en", "ur"):
        assert "quote_translation" in checks.content_schema(language)["properties"]["lesson"]["required"]
    assert "quote_translation" not in checks.content_schema("ar")["properties"]["lesson"]["required"]


# -- bundles, seeds, review and the bundle check ------------------------------------------------


def test_an_arabic_bundle_is_written_and_loaded_like_the_others(seeded, tmp_path, monkeypatch):
    primers, _ = build(seeded)
    path = bundles.write_bundle(seeded, primers["ar"], tmp_path)
    assert path.name == f"{FROM_KEY.replace(':', '-')}_{TO_KEY.replace(':', '-')}.ar.json"
    bundle = json.loads(path.read_text(encoding="utf-8"))
    for row in seeded.scalars(select(Primer)):
        seeded.delete(row)
    seeded.commit()
    monkeypatch.setattr(bundles, "PRIMERS_DIR", tmp_path)
    assert generation.load_seeds(seeded) == 1
    loaded = seeded.scalar(select(Primer).where(Primer.language == "ar"))
    assert loaded.status == Primer.READY and loaded.content == bundle["primer"]["content"]
    assert loaded.primer_key == current_primer_key(FROM_KEY, TO_KEY, "ar")


def test_the_review_list_takes_an_arabic_bundle_in_its_stride(seeded):
    primers, _ = build(seeded)
    made = [bundles.export_bundle(seeded, primers[language]) for language in ("en", "ur", "ar")]
    text = review.review_markdown(made, {(FROM_KEY, TO_KEY): 1})
    assert "Urdu (translated by this app)" in text
    assert "Arabic (translated" not in text


def test_the_bundle_check_finds_quran_wording_in_an_arabic_bundle(seeded, monkeypatch):
    from scripts import check_bundles

    primers, _ = build(seeded)
    bundle = bundles.export_bundle(seeded, primers["ar"])
    monkeypatch.setattr(check_bundles, "quran_scripts", lambda: {"text_simple": dict(NEUTRAL_VERSES)})
    assert check_bundles.quran_wording_faults(bundle["primer"]["content"], bundle) == []
    bundle["primer"]["content"]["themes"][0]["gist"] = f"[نص] {FOUR_WORDS}"
    faults = check_bundles.quran_wording_faults(bundle["primer"]["content"], bundle)
    assert len(faults) == 1 and faults[0].startswith("theme.1.gist: words 2 to 5")


# -- the queue ----------------------------------------------------------------------------------


@pytest.fixture()
def no_outside_calls(monkeypatch):
    monkeypatch.setattr(generation, "_qaf_searches_this_week", lambda: 0)
    monkeypatch.setattr("app.quran_store.ensure_range", lambda session, a, b: [])
    fakes = {"qaf": FakeQaf(), "llm": FakeLLM()}
    monkeypatch.setattr(generation, "_providers", lambda: (fakes["qaf"], fakes["llm"]))
    return fakes


def test_a_save_queues_arabic_with_the_others_as_one_run_and_the_worker_makes_it(seeded, no_outside_calls):
    primers = generation.enqueue_range(seeded, FROM_KEY, TO_KEY)
    assert [(p.language, p.status) for p in primers] == [("en", "queued"), ("ur", "queued"), ("ar", "queued")]
    assert primers[2].stage_versions == versions.primer_stage_versions("ar")
    from app.models import EventLog

    assert len(seeded.scalars(select(EventLog).where(EventLog.kind == EventLog.GENERATION)).all()) == 1
    assert generation.run_pending() == 3
    seeded.expire_all()
    assert {p.language: p.status for p in seeded.scalars(select(Primer))} == {"en": "ready", "ur": "ready", "ar": "ready"}


def test_try_again_puts_a_failed_arabic_primer_back_with_its_english_one(seeded, no_outside_calls):
    from tests.helpers_pipeline import good_outline

    bad = good_outline()
    bad["themes"][1]["from_key"] = "1:7"
    no_outside_calls["llm"] = FakeLLM(outline=[bad])
    generation.enqueue_range(seeded, FROM_KEY, TO_KEY)
    generation.run_pending()
    seeded.expire_all()
    assert {p.status for p in seeded.scalars(select(Primer))} == {"failed"}

    english = generation.find_primer(seeded, FROM_KEY, TO_KEY, "en")
    generation.retry_failed(seeded, english)
    seeded.expire_all()
    assert {p.language: p.status for p in seeded.scalars(select(Primer))} == {
        "en": "queued", "ur": "queued", "ar": "queued",
    }
    no_outside_calls["llm"] = FakeLLM()
    assert generation.run_pending() == 3


# -- the script ----------------------------------------------------------------------------------


def test_the_generate_script_plans_arabic_alone_with_its_cost(tmp_path, monkeypatch, capsys):
    from app import db
    from app.config import reset_settings
    from scripts import generate

    for name in ("QAF_API_KEY", "PRIMER_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY", "QF_CLIENT_ID", "QF_CLIENT_SECRET"):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'none.db'}")
    reset_settings()
    try:
        assert generate.main(["--nights", "1-30", "--languages", "ar", "--dry-run"]) == 0
    finally:
        db.session.remove()
        monkeypatch.undo()
        reset_settings()
    said = capsys.readouterr().out
    assert "Languages: ar" in said and "To build: 30 primer(s)" in said
    assert f"ar ${generate.ESTIMATED_DOLLARS['ar']:.2f}" in said
    assert "Qaf searches: at most 0" in said
    assert not (tmp_path / "none.db").exists()


def test_a_trial_run_writes_its_bundles_and_review_list_elsewhere(tmp_path, monkeypatch):
    from scripts import generate

    monkeypatch.setattr(generate, "REVIEW_FILE", tmp_path / "kept-review.md")
    (tmp_path / "trial").mkdir()
    assert generate.write_review({}, tmp_path / "trial", tmp_path / "trial" / "review.md") is True
    assert (tmp_path / "trial" / "review.md").exists()
    assert not (tmp_path / "kept-review.md").exists()


# -- the in-depth summary in Arabic ------------------------------------------------------------


def _five_paragraphs() -> dict:
    """A sound Prompt 8 answer whose first section has three paragraphs (five in all)."""
    from tests.helpers_pipeline import DETAIL_SPANS, _words

    return {
        "sections": [
            {
                "from_key": a, "to_key": b, "heading": f"[section {n} heading]",
                "paragraphs": [f"[section {n} paragraph {k}] {_words(34)}" for k in range(1, 4 if n == 1 else 2)],
            }
            for n, (a, b) in enumerate(DETAIL_SPANS, start=1)
        ]
    }


def _arabic_detail_with(fault: str):
    from tests.helpers_pipeline import part_strings_reply

    def reply(prompt):
        made = part_strings_reply(prompt)
        if "into Arabic" in prompt:
            for entry in made:
                if entry["id"] == "s1.p2":
                    entry["text"] = fault
        return made

    return reply


@pytest.mark.parametrize("fault", [f"[نص] {_MARKED}", f"[نص] {FOUR_WORDS}"], ids=["vowel marks", "quran wording"])
def test_a_paragraph_of_the_arabic_summary_still_at_fault_is_taken_out_and_the_rest_kept(seeded, fault):
    llm = FakeLLM(detail=[_five_paragraphs()], detail_strings=_arabic_detail_with(fault))
    primers, _ = build(seeded, llm=llm)
    english, arabic = primers["en"].content["detail"], primers["ar"].content["detail"]
    assert len(arabic_calls(llm, "detail_strings")) == 2
    assert arabic is not None
    assert [len(s["paragraphs"]) for s in english["sections"]] == [3, 1, 1]
    assert [len(s["paragraphs"]) for s in arabic["sections"]] == [2, 1, 1]
    gone = english["sections"][0]["paragraph_ids"][1]
    assert gone not in arabic["sections"][0]["paragraph_ids"]
    assert fault not in json.dumps(arabic, ensure_ascii=False)
    # Urdu, held to its own rules, keeps all five.
    assert [len(s["paragraphs"]) for s in primers["ur"].content["detail"]["sections"]] == [3, 1, 1]


def test_a_single_vowelled_word_loses_its_marks_and_two_side_by_side_are_refused():
    one = "[نص] " + _MARKED.split()[0] + " نص"
    two = "[نص] " + " ".join(_MARKED.split()[:2]) + " نص"
    assert translate.plain_arabic(one) == "[نص] قال نص"
    assert checks.written_like_quran_text(translate.plain_arabic(two))
    assert translate.plain_arabic(two) == two


def test_an_arabic_string_with_one_vowelled_word_is_kept_without_its_marks(seeded):
    def strings(prompt):
        made = strings_reply(prompt)
        if "into Arabic" in prompt:
            made[1]["text"] = "[نص] " + _MARKED.split()[3]
        return made

    llm = FakeLLM(strings=strings)
    primers, _ = build(seeded, llm=llm)
    assert len(arabic_calls(llm, "strings")) == 1
    title = primers["ar"].content["themes"][0]["title"]
    assert title == "[نص] المدرسة"


def test_each_paragraph_of_the_arabic_summary_may_come_from_either_reply(seeded):
    from tests.helpers_pipeline import part_strings_reply

    calls = {"n": 0}

    def reply(prompt):
        made = part_strings_reply(prompt)
        if "into Arabic" in prompt:
            calls["n"] += 1
            bad = "s1.p1" if calls["n"] == 1 else "s1.p3"
            for entry in made:
                if entry["id"] == bad:
                    entry["text"] = f"[نص] {FOUR_WORDS}"
        return made

    llm = FakeLLM(detail=[_five_paragraphs()], detail_strings=reply)
    primers, _ = build(seeded, llm=llm)
    arabic = primers["ar"].content["detail"]
    assert [len(s["paragraphs"]) for s in arabic["sections"]] == [3, 1, 1]  # nothing taken out
    assert FOUR_WORDS not in json.dumps(arabic, ensure_ascii=False)


def test_each_arabic_quiz_question_may_come_from_either_reply(seeded):
    from tests.helpers_pipeline import part_strings_reply

    calls = {"n": 0}

    def reply(prompt):
        made = part_strings_reply(prompt)
        if "into Arabic" in prompt:
            calls["n"] += 1
            bad = "q1.explain" if calls["n"] == 1 else "q2.explain"
            for entry in made:
                if entry["id"] == bad:
                    entry["text"] = f"[نص] {FOUR_WORDS}"
        return made

    llm = FakeLLM(quiz_strings=reply)
    primers, _ = build(seeded, llm=llm)
    english, arabic = primers["en"].content["quiz"], primers["ar"].content["quiz"]
    assert [q["id"] for q in arabic] == [q["id"] for q in english]
    assert FOUR_WORDS not in json.dumps(arabic, ensure_ascii=False)

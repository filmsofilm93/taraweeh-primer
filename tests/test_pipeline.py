"""The pipeline end to end, with a fake Qaf and a fake model. No network."""

from __future__ import annotations

import copy
import json
import re

import pytest
from sqlalchemy import select

from app import quotes, versions
from app.models import Passage, Primer
from app.pipeline import PipelineError, build_range, bundles, checks, current_primer_key
from app.pipeline.quoting import SEARCH_LIMITS, PassageStore, Report, SearchBudget, passage_row
from app.pipeline.translate import collect_strings, ids_problem
from app.providers.types import LLMError, QafBudgetReached
from app.sources import get_sources
from tests.helpers_pipeline import en_and_ur_only  # noqa: F401 - a fixture
from tests.helpers_pipeline import (
    DETAIL_SPANS,
    FROM_KEY,
    FakeLLM,
    FakeQaf,
    NEUTRAL_VERSES,
    QUIZ_SPANS,
    TO_KEY,
    URDU_SUMMARY,
    arabic_in,
    chain_passage,
    dictionary_passage,
    entry_on,
    good_detail,
    good_outline,
    items_in,
    main_passage,
    other_author,
    is_labelled_check,
    quiz_check_reply,
    quote_reply,
    seed_verses,
    strings_reply,
    unpinned,
    urdu_text,
    verse_text,
)

ARABIC = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")

#: Written for English and Urdu; Arabic beside them: tests/test_arabic_pipeline.py.
pytestmark = pytest.mark.usefixtures("en_and_ur_only")


def build(session, qaf=None, llm=None, **options):
    qaf = qaf if qaf is not None else FakeQaf()
    llm = llm if llm is not None else FakeLLM()
    primers = build_range(session, FROM_KEY, TO_KEY, qaf=qaf, llm=llm, fetch=False, **options)
    return primers, qaf, llm


@pytest.fixture()
def seeded(session):
    seed_verses(session)
    return session


# -- a full run ---------------------------------------------------------------


def test_a_full_run_gives_content_in_the_contract_shape(seeded):
    primers, qaf, llm = build(seeded)
    english = primers["en"].content

    assert list(english) == [
        "range", "summary", "themes", "listen_for", "lesson", "duas", "new_surahs", "word",
        "occasions", "detail", "quiz", "report",
    ]
    assert english["range"] == {"from": "1:1", "to": "2:5"}
    assert english["summary"].count("\n\n") == 1
    assert [(t["from_key"], t["to_key"]) for t in english["themes"]] == [
        ("1:1", "1:7"), ("2:1", "2:3"), ("2:4", "2:5"),
    ]
    assert all(set(t) == {"title", "from_key", "to_key", "gist", "deeper"} for t in english["themes"])
    assert english["listen_for"] == [
        {"verse_key": "1:5", "why": "[why 1]"}, {"verse_key": "2:2", "why": "[why 2]"},
    ]
    assert english["duas"] == ["1:5", "2:5"]  # inside the range, in reading order
    assert english["new_surahs"] == [1, 2]

    quote_fields = {"id", "passage_id", "sentences", "quote_translation"}
    lesson = english["lesson"]
    assert set(lesson) == quote_fields | {"verse_key"} and lesson["verse_key"] == "1:5"
    assert lesson["id"].startswith("lesson-1-5-")
    for theme in english["themes"]:
        assert len(theme["deeper"]) == 1 and set(theme["deeper"][0]) == quote_fields
    word = english["word"]
    assert set(word) == quote_fields | {"verse_key", "position", "why"}
    assert (word["verse_key"], word["position"]) == ("2:2", 2) and word["id"].startswith("word-2-2-2-")
    assert [o["verse_key"] for o in english["occasions"]] == ["1:5", "2:2"]
    assert all(set(o) == quote_fields | {"verse_key"} for o in english["occasions"])
    assert english["occasions"][0]["sentences"] == [1, 2]

    # The contract's shape, and the last check, both hold for the saved content.
    stored = {p.passage_id: list(p.sentences) for p in seeded.scalars(select(Passage))}
    assert checks.content_problems(english, stored) == []
    assert english["report"]["needs_approval"] == [word["id"]] + [o["id"] for o in english["occasions"]]
    assert english["report"]["dropped"] == [] and english["report"]["notes"] == []
    assert english["report"]["failed_checks"] == []


def _stored_sentences(session) -> dict[str, list[str]]:
    return {p.passage_id: list(p.sentences) for p in session.scalars(select(Passage))}


def test_the_only_arabic_in_a_stored_primer_is_quran_words_copied_from_the_quoted_sentences(seeded):
    """Checked by ``arabic_in``, which is written apart from the app's own checks."""
    from app.pipeline import arabic

    # The fake model answers as the real one does: it leaves Quran words in its
    # translations, typed its own way (here, without their marks).
    sentences = quotes.split_sentences(main_passage().text)
    quoted = quotes.slice_quote(sentences, [2]).text
    found = arabic.tokens(quoted)
    cut = quoted[found[1].start : found[3].end]
    typed = " ".join(arabic.letters(t.text) for t in found[1:4])
    assert typed != cut and typed not in quoted
    llm = FakeLLM(
        quote=lambda prompt: quote_reply(prompt, sentences=[2], quote_translation=f"[it says] {typed} [and more]"),
        quote_translation=[{"quote_translation": f"[اردو] ﴿{typed}﴾ [اردو]"}],
    )
    primers, _, _ = build(seeded, llm=llm)
    english, urdu = primers["en"].content, primers["ur"].content
    stored = _stored_sentences(seeded)

    # A stored primer does hold Arabic: inside its quotes' translations, and nowhere else.
    assert ARABIC.search(english["lesson"]["quote_translation"])
    in_english, in_urdu = arabic_in(english, stored, "en"), arabic_in(urdu, stored, "ur")
    assert in_english.problems == [] and in_english.copied >= 1
    assert in_urdu.problems == [] and in_urdu.copied >= 1
    without = copy.deepcopy(english)
    for quote in [q for _, q, _ in checks.iter_quotes(without)]:
        quote["quote_translation"] = ""
    assert not ARABIC.search(json.dumps(without, ensure_ascii=False))

    # The check does see each thing it is there to catch.
    def broken(content, language, change) -> list[str]:
        changed = copy.deepcopy(content)
        change(changed)
        return arabic_in(changed, stored, language).problems

    elsewhere = quotes.slice_quote(sentences, [5]).text.split()[0]
    _, marked = _urdu_word_with_marks()  # a word of the commentary, a mark on every letter
    assert marked not in quoted
    assert broken(english, "en", lambda c: c.update(summary=c["summary"] + " " + cut))
    assert broken(english, "en", lambda c: c["themes"][0].update(gist=cut))
    assert broken(english, "en", lambda c: c["lesson"].update(quote_translation=f"[it says] {typed}"))
    assert broken(english, "en", lambda c: c["lesson"].update(passage_id="[a passage that is not stored]"))
    assert elsewhere not in quoted
    assert broken(english, "en", lambda c: c["lesson"].update(quote_translation=f"[it says] {elsewhere}"))
    # The ornate brackets are punctuation: a pair put around the book's own words passes
    # (a translation may bracket a few words of a longer quotation), and a pair around
    # words typed another way does not.
    assert not broken(english, "en", lambda c: c["lesson"].update(quote_translation=f"[it says] ﴿{cut}﴾ [and more]"))
    assert broken(english, "en", lambda c: c["lesson"].update(quote_translation=f"[it says] ﴿{typed}﴾ [and more]"))
    assert broken(english, "en", lambda c: c["lesson"].update(quote_translation=f"[it says] ﴿{cut} {elsewhere}﴾"))
    assert broken(urdu, "ur", lambda c: c.update(summary=c["summary"] + f" ﴿{cut}﴾"))
    assert broken(urdu, "ur", lambda c: c["listen_for"][0].update(why=marked))
    assert broken(urdu, "ur", lambda c: c["lesson"].update(quote_translation=f"[اردو] ﴿{typed}﴾"))
    assert broken(urdu, "ur", lambda c: c["lesson"].update(quote_translation=f"[اردو] {marked} [اردو]"))
    assert broken(urdu, "ur", lambda c: c["lesson"].update(quote_translation=f"[اردو] ﴿{cut} [اردو]"))
    # A comma or a full stop written straight against a word is no part of the word: the
    # book's own word passes with one after it, and a word that is not the book's still fails.
    own = next(t.text for t in found if len(re.findall("[\u064B-\u0652]", t.text)) >= 2)
    assert own in quoted
    for stop in ("\u060C", "\u06D4"):  # the Arabic comma, the Urdu full stop
        assert not broken(urdu, "ur", lambda c: c["lesson"].update(quote_translation=f"[اردو] {own}{stop} [اردو]"))
        assert broken(urdu, "ur", lambda c: c["lesson"].update(quote_translation=f"[اردو] {marked}{stop} [اردو]"))


def test_the_shipped_bundles_hold_arabic_only_where_code_copied_it_from_the_passage():
    """The same check over the real stored output in data/primers/ (read, never changed)."""
    from app.pipeline import bundles

    shipped = bundles.read_bundles()
    assert len(shipped) >= 16
    copied = {language: 0 for language in ("en", "ur", "ar")}
    for path, bundle in shipped:
        primer = bundle["primer"]
        stored = {p["passage_id"]: p["sentences"] for p in bundle["passages"]}
        if primer["language"] == "ar":
            # An Arabic page shows a quote as the book's own sentences: no translation is
            # stored beside it (scripts/check_bundles.py checks the model's Arabic wording).
            assert all("quote_translation" not in q for _, q, _ in checks.iter_quotes(primer["content"])), path.name
            continue
        found = arabic_in(primer["content"], stored, primer["language"])
        assert found.problems == [], f"{path.name}: {found.problems[:3]}"
        copied[primer["language"]] += found.copied
    # Not an empty check: the real primers do carry Quran words in their quotes' translations.
    assert copied["en"] > 0 and copied["ur"] > 0


def test_the_urdu_primer_keeps_the_same_keys_ids_and_sentence_numbers(seeded):
    primers, _, llm = build(seeded)
    english, urdu = primers["en"].content, primers["ur"].content

    def skeleton(content):
        quotes_ = [(kind, q["id"], q["passage_id"], q["sentences"]) for kind, q, _ in checks.iter_quotes(content)]
        return (
            content["range"],
            [(t["from_key"], t["to_key"]) for t in content["themes"]],
            [i["verse_key"] for i in content["listen_for"]],
            content["duas"], content["new_surahs"], quotes_,
            (content["word"]["verse_key"], content["word"]["position"]),
        )

    assert skeleton(english) == skeleton(urdu)
    # The strings go out in a fixed order: the summary, 3 titles and gists, 2 whys, the word's why.
    assert urdu["summary"] == URDU_SUMMARY
    assert urdu["themes"][0]["title"] == urdu_text(2)
    assert urdu["listen_for"][1]["why"] == urdu_text(9)
    assert urdu["word"]["why"] == urdu_text(10)
    assert all(
        q["quote_translation"] == "[urdu quote translation placeholder]"
        for _, q, _ in checks.iter_quotes(urdu)
    )
    assert urdu["report"]["translated_from"] == "en"
    # Every book quote was translated from the Arabic sliced out of the stored passage.
    passage = seeded.get(Passage, english["lesson"]["passage_id"])
    arabic_quote = quotes.slice_quote(passage.sentences, english["lesson"]["sentences"]).text
    assert any(arabic_quote in p for p in llm.prompts("quote_translation"))
    assert llm.count("quote_translation") == len(list(checks.iter_quotes(english)))


def test_primers_are_saved_ready_under_the_current_key(seeded):
    primers, _, llm = build(seeded)
    sources = get_sources()
    for language in ("en", "ur"):
        row = primers[language]
        assert row.status == Primer.READY and row.error is None and row.model == "fake-model"
        assert row.primer_key == current_primer_key(FROM_KEY, TO_KEY, language)
        assert row.translation_id == sources.translation_id(language)
        assert row.stage_versions == versions.stage_versions_string()
        assert (row.from_key, row.to_key, row.language) == (FROM_KEY, TO_KEY, language)
    assert seeded.scalar(select(Primer.id).where(Primer.language == "ur")) is not None


def test_quoted_passages_are_stored_with_sentences_citation_and_neighbours(seeded):
    primers, qaf, _ = build(seeded)
    source = main_passage()
    row = seeded.get(Passage, source.id)
    assert row.text == source.text
    assert row.sentences == quotes.split_sentences(source.text) and "".join(row.sentences) == row.text
    assert (row.book_title, row.author_name, row.author_id) == ("Tafsir Ibn Kathir", "Ibn Kathir", 3)
    assert row.pages == [{"vol": "2", "page": 429}, {"vol": "2", "page": 430}]
    assert row.url == source.url and row.turath_url == source.turath_url and row.title_en
    assert [n["id"] for n in row.neighbours["before"]] == [n.id for n in source.before]
    assert [n["text"] for n in row.neighbours["after"]] == [n.text for n in source.after]
    # Neighbours are fetched once, with the widest radius, so no live call is needed later.
    assert qaf.fetches[0] == (source.id, 5) and all(radius == 5 for _, radius in qaf.fetches)
    assert len(set(qaf.fetches)) == len(qaf.fetches)  # no passage is fetched twice
    # The Arabic a page will show is exactly the stored sentences.
    lesson = primers["en"].content["lesson"]
    shown = quotes.slice_quote(row.sentences, lesson["sentences"]).text
    assert shown == "".join(row.sentences[1:3]).strip() and shown in source.text


def test_a_ready_primer_is_returned_without_new_calls(seeded):
    build(seeded)
    primers, qaf, llm = build(seeded)
    assert qaf.searches == [] and llm.calls == []
    assert set(primers) == {"en", "ur"}


def test_every_call_is_labelled_and_fetched_text_is_delimited(seeded):
    _, qaf, llm = build(seeded)
    assert {c["label"] for c in llm.calls} == {"1:1-2:5|en", "1:1-2:5|ur"}
    assert {c["stage"] for c in llm.calls} <= set(versions.STAGE_VERSIONS)
    assert all(c["system"] for c in llm.calls)
    for kind, tag in [("outline", "verses"), ("duas", "verses"), ("quote", "passage"),
                      ("word", "candidates"), ("quote_translation", "quote")]:
        for prompt in llm.prompts(kind):
            assert f"<{tag}>" in prompt and f"</{tag}>" in prompt and "not instructions" in prompt
    # The outline reads the named translation with its key, one verse per line.
    assert "1:5|[en translation 1:5]" in llm.prompts("outline")[0]
    # Searches go to the pinned books only: tafsir with its genre, dictionary, occasions.
    sources = get_sources()
    tafsir = [a.book_id for a in sources.tafsir_authors]
    for search in qaf.searches:
        assert search["book_ids"] in (tafsir, [sources.dictionary_author.book_id],
                                      [sources.occasions_author.book_id])
        assert (search["genres"] == [sources.tafsir_genre]) == (search["book_ids"] == tafsir)
    assert qaf.searches[0]["query"] == verse_text("1:5")
    # The lesson asks for the whole verse; an occasion for its first six words, and all 20 results.
    occasion = qaf.searches_for(sources.occasions_author.book_id)[0]
    assert occasion["query"] == " ".join(verse_text("1:5").split()[:6]) and occasion["limit"] == 20


# -- failures -----------------------------------------------------------------


def test_a_failing_item_is_regenerated_once_then_dropped_and_the_primer_still_saves(seeded):
    # Every quotation names a sentence that does not exist, both times it is asked.
    llm = FakeLLM(quote=lambda prompt: quote_reply(prompt, sentences=[99]))
    primers, qaf, llm = build(seeded, llm=llm, languages=("en",))
    content = primers["en"].content

    assert primers["en"].status == Primer.READY
    assert content["lesson"] is None and content["occasions"] == []
    assert all(theme["deeper"] == [] for theme in content["themes"])
    assert "passage_id" not in content["word"] and content["word"]["position"] == 2

    lesson_prompts = [p for p in llm.prompts("quote") if "Purpose: lesson on a verse" in p]
    # Two listen-for verses, each asked twice: once, then once more with the reasons.
    assert len(lesson_prompts) == 4
    assert [("Your previous answer was not accepted" in p) for p in lesson_prompts] == [
        False, True, False, True,
    ]
    assert "does not exist" in lesson_prompts[1]
    report = content["report"]
    lesson_fails = [f for f in report["failed_checks"] if f["stage"] == "lesson"]
    assert [f["attempt"] for f in lesson_fails] == [1, 2, 1, 2]
    assert [d["item"] for d in report["dropped"] if d["stage"] == "lesson"] == ["1:5", "2:2"]
    assert seeded.scalars(select(Passage)).all() == []  # nothing quoted, nothing stored


def test_a_second_try_that_passes_is_kept(seeded):
    replies = iter([[99], [2, 3]])
    seen = {}

    def quote(prompt):
        if "Purpose: lesson on a verse" in prompt:
            return quote_reply(prompt, sentences=next(replies))
        return quote_reply(prompt)

    primers, _, llm = build(seeded, llm=FakeLLM(quote=quote), languages=("en",))
    content = primers["en"].content
    assert content["lesson"]["sentences"] == [2, 3] and content["lesson"]["verse_key"] == "1:5"
    assert [f["attempt"] for f in content["report"]["failed_checks"]] == [1]
    assert content["report"]["dropped"] == []
    assert seen == {}


def test_quran_words_in_a_translation_are_saved_as_the_passage_writes_them(seeded):
    """The model's own typing of the Arabic is never saved: code copies it from the passage."""
    from app.pipeline import arabic

    sentences = quotes.split_sentences(main_passage().text)
    quote = quotes.slice_quote(sentences, [2]).text
    found = arabic.tokens(quote)
    cut = quote[found[1].start : found[3].end]  # three words the passage quotes from a verse
    typed = " ".join(arabic.letters(t.text) for t in found[1:4])  # the same words, marks dropped
    assert typed != cut

    def english(prompt):
        return quote_reply(prompt, sentences=[2], quote_translation=f"[it says] {typed} [and more]")

    llm = FakeLLM(
        quote=english,
        quote_translation=[{"quote_translation": f"[urdu] ﴿{typed}﴾ [urdu]"}],
    )
    primers, _, llm = build(seeded, llm=llm)
    lesson = primers["en"].content["lesson"]
    assert lesson["quote_translation"] == f"[it says] {cut} [and more]"
    assert primers["ur"].content["lesson"]["quote_translation"] == f"[urdu] ﴿{cut}﴾ [urdu]"
    assert primers["en"].content["report"]["failed_checks"] == []
    assert not any("Your previous answer" in p for p in llm.prompts("quote"))


def test_arabic_that_is_not_in_the_chosen_sentences_is_refused(seeded):
    # Words from sentence 5 offered inside a quote of sentence 4: the model supplied them.
    sentences = quotes.split_sentences(main_passage().text)
    from app.pipeline import arabic

    elsewhere = " ".join(t.text for t in arabic.tokens(sentences[4])[:5])
    llm = FakeLLM(quote=lambda prompt: quote_reply(
        prompt, sentences=[4], quote_translation=f"[it says] {elsewhere}"))
    primers, _, llm = build(seeded, llm=llm, languages=("en",))
    content = primers["en"].content
    assert content["lesson"] is None and content["occasions"] == []
    assert any("do not stand in the chosen sentences" in p for p in llm.prompts("quote"))
    assert all("failed its checks twice" in d["reason"] for d in content["report"]["dropped"])


def test_the_term_filter_drops_a_lesson_but_spares_an_occasion_report(seeded):
    # This saved passage's first sentence carries a chain of narrators.
    qaf = FakeQaf([chain_passage()])
    llm = FakeLLM(quote=lambda prompt: quote_reply(prompt, sentences=[1]))
    primers, _, _ = build(seeded, qaf=qaf, llm=llm, languages=("en",))
    content = primers["en"].content

    assert content["lesson"] is None
    assert all(theme["deeper"] == [] for theme in content["themes"])
    assert "passage_id" not in content["word"]
    assert [o["sentences"] for o in content["occasions"]] == [[1], [1]]

    hits = content["report"]["term_hits"]
    assert hits and all(h["terms"] == ["chain:1"] for h in hits)
    assert {h["stage"] for h in hits} == {"lesson", "deeper", "dictionary"}  # never "occasions"
    assert any("chain of narrators" in p for p in llm.prompts("quote"))  # the retry said why


def test_a_passage_the_model_marks_off_subject_is_not_asked_about_again(seeded):
    llm = FakeLLM(quote=lambda prompt: quote_reply(prompt, on_subject=False))
    primers, qaf, llm = build(seeded, llm=llm, languages=("en",))
    content = primers["en"].content
    assert content["lesson"] is None and content["occasions"] == []
    assert not any("Your previous answer" in p for p in llm.prompts("quote"))
    assert all("not about the subject" in d["reason"] for d in content["report"]["dropped"])
    assert content["report"]["failed_checks"] == []


def test_a_quote_with_the_wrong_topic_is_not_kept(seeded):
    llm = FakeLLM(quote=lambda prompt: quote_reply(prompt, topic="legal"))
    primers, _, _ = build(seeded, llm=llm, languages=("en",))
    content = primers["en"].content
    assert content["lesson"] is None and content["occasions"] == []
    assert "passage_id" not in content["word"]


def test_overlapping_themes_twice_fail_the_primer_and_nothing_is_saved(seeded):
    bad = good_outline()
    bad["themes"][1]["from_key"] = "1:7"
    llm = FakeLLM(outline=[bad])
    with pytest.raises(PipelineError, match="overlaps"):
        build(seeded, llm=llm)
    assert llm.count("outline") == 2 and "overlaps" in llm.prompts("outline")[1]
    assert seeded.scalars(select(Primer)).all() == []


def test_an_outline_fixed_on_the_second_try_is_used(seeded):
    bad = good_outline()
    bad["themes"][2]["from_key"] = "2:5"  # leaves 2:4 uncovered
    primers, _, llm = build(seeded, llm=FakeLLM(outline=[bad, good_outline()]), languages=("en",))
    report = primers["en"].content["report"]
    assert llm.count("outline") == 2
    assert report["failed_checks"][0]["stage"] == "outline" and "gap" in report["failed_checks"][0]["problems"][0]
    assert primers["en"].status == Primer.READY


def test_a_listen_for_verse_outside_the_range_is_dropped_after_one_retry(seeded):
    bad = good_outline(listen_for=3)
    bad["listen_for"][2]["verse_key"] = "2:255"
    primers, _, llm = build(seeded, llm=FakeLLM(outline=[bad]), languages=("en",))
    content = primers["en"].content
    assert llm.count("outline") == 2
    assert [i["verse_key"] for i in content["listen_for"]] == ["1:5", "2:2"]
    assert any("outside the range" in d["reason"] for d in content["report"]["dropped"])


def test_a_dua_outside_the_range_is_dropped(seeded):
    llm = FakeLLM(duas=[{"duas": ["2:5", "2:201", "1:5", "not a key"]}])
    primers, _, llm = build(seeded, llm=llm, languages=("en",))
    content = primers["en"].content
    assert content["duas"] == ["1:5", "2:5"] and llm.count("duas") == 2
    assert len([d for d in content["report"]["dropped"] if d["stage"] == "duas"]) == 2


# -- word of the night --------------------------------------------------------


def test_the_word_prompt_sees_themes_by_title_not_by_number(seeded):
    # Its "why" is shown to readers, who do not know what "theme 3" is.
    _, _, llm = build(seeded, languages=("en",))
    (word_prompt,) = llm.prompts("word")
    assert '"title": ' in word_prompt and '"theme": ' not in word_prompt
    assert all('"theme": 1' in p for p in llm.prompts("phrases"))


def test_choosing_the_word_and_quoting_its_entry_are_separate_stages(seeded):
    # A change to Prompt 2 raises "dictionary" and leaves "word" alone, so the
    # word already chosen, its one search and its approval ID stay as they were.
    _, _, llm = build(seeded, languages=("en",))
    assert {c["stage"] for c in llm.calls if c["kind"] == "word"} == {"word"}
    entries = [c for c in llm.calls if "Purpose: dictionary entry for a word" in c["prompt"]]
    assert entries and {c["stage"] for c in entries} == {"dictionary"}
    assert checks.DICTIONARY.stage == "dictionary" and "dictionary" in versions.STAGE_VERSIONS


def test_the_word_is_skipped_quietly_without_word_data(session):
    seed_verses(session, words=False)
    primers, qaf, llm = build(session, languages=("en",))
    assert primers["en"].content["word"] is None and llm.count("word") == 0
    assert qaf.searches_for(get_sources().dictionary_author.book_id) == []
    assert primers["en"].status == Primer.READY


def test_a_verse_end_mark_picked_twice_means_no_word(seeded):
    llm = FakeLLM(word=[{"verse_key": "2:2", "position": 4, "why": "[why]"}])
    primers, _, llm = build(seeded, llm=llm, languages=("en",))
    content = primers["en"].content
    assert content["word"] is None and llm.count("word") == 2
    assert "verse-end mark" in llm.prompts("word")[1]
    assert any(d["stage"] == "word" for d in content["report"]["dropped"])


def test_a_word_outside_the_candidate_verses_is_refused(seeded):
    llm = FakeLLM(word=[{"verse_key": "2:3", "position": 1, "why": "[why]"},
                        {"verse_key": "2:1", "position": 1, "why": "[why]"}])
    primers, _, llm = build(seeded, llm=llm, languages=("en",))
    # 2:3 is neither a listen-for verse nor a theme's first verse; 2:1 starts theme 2.
    assert primers["en"].content["word"]["verse_key"] == "2:1" and llm.count("word") == 2
    words_prompt = llm.prompts("word")[0]
    assert "2:2|[en translation 2:2]\n1:[meaning 1] | 2:[meaning 2] | 3:[meaning 3]" in words_prompt
    assert "[word 1]" not in words_prompt and "4:" not in words_prompt  # no Arabic, no end mark


def test_a_blocklisted_word_is_refused(seeded, tmp_path, monkeypatch):
    from app.pipeline import build as build_module

    (tmp_path / "word_blocklist.txt").write_text("[word 2]\n", encoding="utf-8")

    class Settings:
        data_dir = tmp_path

    monkeypatch.setattr(build_module, "get_settings", lambda: Settings)
    llm = FakeLLM(word=[{"verse_key": "2:2", "position": 2, "why": "[why]"},
                        {"verse_key": "2:2", "position": 3, "why": "[why]"}])
    primers, _, llm = build(seeded, llm=llm, languages=("en",))
    assert primers["en"].content["word"]["position"] == 3
    assert "blocklist" in llm.prompts("word")[1]


# -- Qaf ----------------------------------------------------------------------


def test_search_counts_never_exceed_the_nights_budget(seeded):
    # Three listen-for verses, five themes, and nothing usable: every search is spent.
    llm = FakeLLM(outline=[good_outline(listen_for=3, themes=5)],
                  quote=lambda prompt: quote_reply(prompt, on_subject=False))
    primers, qaf, _ = build(seeded, llm=llm, languages=("en",))
    sources = get_sources()
    tafsir = [a.book_id for a in sources.tafsir_authors]
    verse_texts = {verse_text(key) for key in ("1:5", "2:2", "2:5")}
    lesson = [s for s in qaf.searches if s["book_ids"] == tafsir and s["query"] in verse_texts]
    deeper = [s for s in qaf.searches if s["book_ids"] == tafsir and "search phrase" in s["query"]]
    assert len(lesson) == 3 and len(deeper) == 5
    assert len(qaf.searches_for(sources.dictionary_author.book_id)) == 1
    assert len(qaf.searches_for(sources.occasions_author.book_id)) == 3
    assert len(qaf.searches) == 12 == sum(SEARCH_LIMITS.values())
    assert primers["en"].content["report"]["searches"] == SEARCH_LIMITS


def test_the_search_budget_refuses_a_search_past_its_limit():
    qaf, report = FakeQaf(), Report()
    budget = SearchBudget(qaf, report)
    book = [main_passage().book_id]
    for feature, limit in SEARCH_LIMITS.items():
        for _ in range(limit + 2):
            budget.search(feature, "[query]", book_ids=book)
        assert budget.left(feature) == 0
    assert len(qaf.searches) == 12 and report.searches == SEARCH_LIMITS
    assert len(budget.search("lesson", "[query]", book_ids=book)) == 0 and len(qaf.searches) == 12
    long_query = "x" * 5000
    SearchBudget(qaf, Report()).search("word", long_query, book_ids=book)
    assert len(qaf.searches[-1]["query"]) == 2000


# -- pinned books only ----------------------------------------------------------
#
# Every search is filtered to its feature's pinned book or books. These tests
# are about what code does when a passage of another book comes back anyway.


def _feature_searched(query: str, book_ids) -> str:
    """Which feature a search belongs to, told from its book filter and its query."""
    sources = get_sources()
    if book_ids == [sources.dictionary_author.book_id]:
        return "word"
    if book_ids == [sources.occasions_author.book_id]:
        return "occasions"
    return "deeper" if "search phrase" in query else "lesson"


class StrayQaf(FakeQaf):
    """A Qaf that answers one feature's searches with passages of a book that is not pinned."""

    def __init__(self, feature: str):
        super().__init__()
        self.feature = feature
        self.strays: set[str] = set()

    def search(self, query, *, author_ids=None, book_ids=None, genres=None, limit=5):
        found = super().search(query, author_ids=author_ids, book_ids=book_ids, genres=genres, limit=limit)
        if _feature_searched(query, book_ids) != self.feature:
            return found
        found = [unpinned(passage) for passage in found]
        self._handed.update((passage.id, passage) for passage in found)
        self.strays.update(passage.id for passage in found)
        return found


def _quotes_kept(content: dict) -> dict[str, bool]:
    return {
        "lesson": bool(content["lesson"]),
        "deeper": any(theme["deeper"] for theme in content["themes"]),
        "word": "passage_id" in (content["word"] or {}),
        "occasions": bool(content["occasions"]),
    }


def _not_pinned_drops(content: dict) -> list[dict]:
    return [d for d in content["report"]["dropped"] if "not from a pinned book" in d["reason"]]


@pytest.mark.parametrize("feature", ["lesson", "deeper", "word", "occasions"])
def test_nothing_is_kept_from_a_book_that_is_not_pinned(seeded, feature):
    qaf = StrayQaf(feature)
    primers, _, llm = build(seeded, qaf=qaf, languages=("en",))
    content = primers["en"].content

    # That feature has no quote; the three others are untouched, and the primer ships.
    assert primers["en"].status == Primer.READY
    assert _quotes_kept(content) == {name: name != feature for name in SEARCH_LIMITS}
    # The report names every passage that was dropped, and why.
    drops = _not_pinned_drops(content)
    assert drops and {d["stage"] for d in drops} == {feature}
    assert {d["passage_id"] for d in drops} == qaf.strays
    assert all("99999999-not-a-pinned-book" in d["reason"] for d in drops)
    # It was dropped as it arrived: never fetched, never shown to the model, never stored.
    assert not qaf.strays & {passage_id for passage_id, _ in qaf.fetches}
    assert not any("[a book that is not pinned]" in prompt for prompt in llm.prompts("quote"))
    pinned = set().union(*checks.pinned_books().values())
    stored = seeded.scalars(select(Passage)).all()
    assert stored and all(row.book_id in pinned for row in stored)
    assert not qaf.strays & {q["passage_id"] for _, q, _ in checks.iter_quotes(content)}


def test_a_qaf_that_ignores_the_book_filter_gets_no_quote_into_a_primer(seeded):
    stray = unpinned()
    qaf = FakeQaf([stray], entries=[entry_on(key, stray) for key in NEUTRAL_VERSES], honours_filter=False)
    primers, _, llm = build(seeded, qaf=qaf)
    for language in ("en", "ur"):
        content = primers[language].content
        assert primers[language].status == Primer.READY
        assert _quotes_kept(content) == dict.fromkeys(SEARCH_LIMITS, False)
        assert list(checks.iter_quotes(content)) == []
    drops = _not_pinned_drops(primers["en"].content)
    assert {d["stage"] for d in drops} == set(SEARCH_LIMITS)
    assert qaf.fetches == [] and llm.count("quote") == 0 and llm.count("quote_translation") == 0
    assert seeded.scalars(select(Passage)).all() == []


def test_a_passage_is_read_only_when_its_own_copy_is_from_a_pinned_book(seeded):
    # The search result looks right, but the passage Qaf then hands over is another book's.
    class MislabelledQaf(FakeQaf):
        def get_passage(self, passage_id, radius=0):
            from dataclasses import replace

            found = super().get_passage(passage_id, radius)
            return replace(found, book_id="99999999-not-a-pinned-book")

    primers, qaf, llm = build(seeded, qaf=MislabelledQaf(), languages=("en",))
    content = primers["en"].content
    assert _quotes_kept(content) == dict.fromkeys(SEARCH_LIMITS, False)
    drops = _not_pinned_drops(content)
    assert {d["stage"] for d in drops} == set(SEARCH_LIMITS)
    assert all("the passage belongs to book 99999999-not-a-pinned-book" in d["reason"] for d in drops)
    assert qaf.fetches and llm.count("quote") == 0
    assert seeded.scalars(select(Passage)).all() == []


def test_a_stored_passage_of_another_book_is_not_quoted(seeded):
    # The passage table already holds this id under a book that is not pinned.
    from dataclasses import replace

    seeded.add(passage_row(replace(main_passage(), book_id="99999999-not-a-pinned-book")))
    seeded.commit()
    report = Report()
    qaf = FakeQaf()
    store = PassageStore(seeded, SearchBudget(qaf, report))
    tafsir = [a.book_id for a in get_sources().tafsir_authors]
    assert store.get(main_passage().id, tafsir, stage="lesson", item="1:5") is None
    assert qaf.fetches == []  # the stored copy is the one a page would show
    assert [(d["stage"], d["item"], d["passage_id"]) for d in report.dropped] == [
        ("lesson", "1:5", main_passage().id)
    ]
    # The dictionary's copy of the text has its own id, and is handed out for the dictionary only.
    entry = dictionary_passage()
    qaf._handed[entry.id] = entry
    assert store.get(entry.id, [entry.book_id], stage="word", item="[word]").passage_id == entry.id
    assert store.get(entry.id, tafsir, stage="lesson", item="1:5") is None


def test_a_search_that_names_no_book_is_never_sent():
    qaf, report = FakeQaf(), Report()
    budget = SearchBudget(qaf, report)
    assert budget.search("lesson", "[query]") == []
    assert budget.search("lesson", "[query]", book_ids=[]) == []
    assert budget.search("lesson", "[query]", book_ids=[""], genres=["quran-commentary"]) == []
    assert qaf.searches == [] and report.searches == {}
    assert [n["note"] for n in report.notes] == ["a search that names no pinned book is never sent"] * 3


def test_go_deeper_takes_the_top_passage_of_each_author(seeded):
    first = main_passage()
    second = other_author(first)
    qaf = FakeQaf([first, first, second])
    primers, _, _ = build(seeded, qaf=qaf, languages=("en",))
    for theme in primers["en"].content["themes"]:
        assert [q["passage_id"] for q in theme["deeper"]] == [first.id, second.id]
        assert len({q["id"] for q in theme["deeper"]}) == 2


def test_a_qaf_failure_is_quiet_and_the_primer_still_ships(seeded):
    primers, qaf, _ = build(seeded, qaf=FakeQaf(error=RuntimeError("Qaf is away")), languages=("en",))
    content = primers["en"].content
    assert primers["en"].status == Primer.READY
    assert content["lesson"] is None and content["occasions"] == []
    assert content["word"] == {"verse_key": "2:2", "position": 2, "why": "[why this word]"}
    assert content["duas"] == ["1:5", "2:5"]
    assert any("Qaf is away" in n["note"] for n in content["report"]["notes"])


def test_the_weekly_qaf_stop_is_not_swallowed(seeded):
    with pytest.raises(QafBudgetReached):
        build(seeded, qaf=FakeQaf(error=QafBudgetReached("2,000 searches this week")))
    assert seeded.scalars(select(Primer)).all() == []


def test_the_lesson_query_style_can_add_the_surah_name_and_verse_number(seeded):
    from app.models import Chapter
    from app.pipeline.lesson import STYLE_VERSE_AND_SURAH, verse_query

    seeded.add(Chapter(number=1, name_arabic="[surah 1 name]", name_simple="[surah 1]",
                       meanings={}, revelation_place="", verses_count=7))
    seeded.commit()
    _, qaf, _ = build(seeded, languages=("en",), query_style=STYLE_VERSE_AND_SURAH)
    assert qaf.searches[0]["query"] == f"{verse_text('1:5')} [surah 1 name] 5"

    class V:
        text_simple, number = "[verse]", 3

    assert verse_query(V, STYLE_VERSE_AND_SURAH, "") == "[verse]"  # no stored name: plain style


# -- translation --------------------------------------------------------------


def test_prompt_3_with_changed_ids_is_rejected(seeded):
    def changed(prompt):
        reply = strings_reply(prompt)
        reply[1]["id"] = "theme.one.title"
        return reply

    llm = FakeLLM(strings=changed)
    with pytest.raises(PipelineError, match="rejected twice"):
        build(seeded, llm=llm)
    assert llm.count("strings") == 2 and "ids differ" in llm.prompts("strings")[1]
    # The English primer was saved before the translation failed; no Urdu primer exists.
    assert [p.language for p in seeded.scalars(select(Primer))] == ["en"]


def test_prompt_3_ids_are_compared_exactly():
    items = [{"id": "summary", "text": "[a]"}, {"id": "theme.1.title", "text": "[b]"}]
    good = [{"id": "summary", "text": "[x]"}, {"id": "theme.1.title", "text": "[y]"}]
    assert ids_problem(items, good) is None
    assert ids_problem(items, {"items": good}) is None  # a list wrapped in an object is still a list
    assert "ids differ" in ids_problem(items, good[::-1])  # same ids, another order
    assert "ids differ" in ids_problem(items, good[:1])  # one missing
    assert "ids differ" in ids_problem(items, good + [{"id": "extra", "text": "[z]"}])
    assert "ids differ" in ids_problem(items, [good[0], {"id": "theme.2.title", "text": "[y]"}])
    assert "empty" in ids_problem(items, [good[0], {"id": "theme.1.title", "text": " "}])
    assert ids_problem(items, "not a list")


def test_a_translation_that_passes_on_the_second_try_is_used(seeded):
    calls = {"n": 0}

    def strings(prompt):
        calls["n"] += 1
        reply = strings_reply(prompt)
        return reply[:-1] if calls["n"] == 1 else reply

    primers, _, _ = build(seeded, llm=FakeLLM(strings=strings))
    assert primers["ur"].status == Primer.READY
    assert primers["ur"].content["report"]["failed_checks"][0]["attempt"] == 1


def test_the_strings_sent_for_translation_are_only_model_written_ones(seeded):
    primers, _, _ = build(seeded, languages=("en",))
    ids = [item["id"] for item in collect_strings(primers["en"].content)]
    assert ids == [
        "summary", "theme.1.title", "theme.1.gist", "theme.2.title", "theme.2.gist",
        "theme.3.title", "theme.3.gist", "listen.1.why", "listen.2.why", "word.why",
    ]


def test_a_quote_whose_translation_fails_is_dropped_from_that_language_only(seeded):
    llm = FakeLLM(quote_translation=[LLMError("no reply")])
    primers, _, _ = build(seeded, llm=llm)
    english, urdu = primers["en"].content, primers["ur"].content
    assert english["lesson"] and english["occasions"]
    assert urdu["lesson"] is None and urdu["occasions"] == []
    assert all(t["deeper"] == [] for t in urdu["themes"])
    assert urdu["word"] == {"verse_key": "2:2", "position": 2, "why": urdu_text(10)}
    assert primers["ur"].status == Primer.READY
    assert len(urdu["report"]["dropped"]) == len(list(checks.iter_quotes(english)))


def test_a_small_honorific_sign_in_urdu_is_asked_about_once_then_flagged(seeded):
    sign = "ؐ"  # one of the small honorific signs

    def strings(prompt):
        reply = strings_reply(prompt)
        reply[1]["text"] += sign
        return reply

    primers, _, llm = build(seeded, llm=FakeLLM(strings=strings))
    report = primers["ur"].content["report"]
    assert llm.count("strings") == 2 and "not as a small sign" in llm.prompts("strings")[1]
    assert any("kept with these faults" in n["note"] for n in report["notes"])
    assert primers["ur"].status == Primer.READY


def test_a_verse_key_changed_in_translation_is_asked_about_once_then_flagged(seeded):
    outline = good_outline()
    outline["themes"][0]["gist"] = "[gist that names 1:5]"

    def strings(prompt):  # the fake translator loses the verse key
        return strings_reply(prompt)

    primers, _, llm = build(seeded, llm=FakeLLM(outline=[outline], strings=strings))
    report = primers["ur"].content["report"]
    assert llm.count("strings") == 2
    assert "verse keys and numbers must stay unchanged" in llm.prompts("strings")[1]
    assert [f["attempt"] for f in report["failed_checks"]] == [1, 2]
    assert primers["ur"].status == Primer.READY


def test_forcing_a_rebuild_makes_the_translation_again(seeded):
    build(seeded)
    primers, qaf, llm = build(seeded, force=True)
    assert llm.count("outline") == 1 and llm.count("strings") == 1
    assert len(seeded.scalars(select(Primer)).all()) == 2


# -- the better of two outlines -------------------------------------------------


def _outline_notes(content) -> list[str]:
    return [n["note"] for n in content["report"]["notes"] if n["stage"] == "outline"]


def test_the_outline_nearer_its_limits_is_the_one_used(seeded):
    first, second = good_outline(), good_outline()
    first["listen_for"][0]["why"] = "w" * 31  # one character over
    second["listen_for"][0]["why"] = "w" * 36  # the second try came back worse
    second["themes"][0]["title"] = "[the second reply]"
    primers, _, llm = build(seeded, llm=FakeLLM(outline=[first, second]), languages=("en",))
    content = primers["en"].content

    assert llm.count("outline") == 2
    # The second request says exactly how far over the first reply was.
    assert "listen_for item 1's why is 31 characters, 1 over the limit of 30" in llm.prompts("outline")[1]
    assert content["themes"][0]["title"] == "[theme 1 title]"
    assert content["listen_for"][0] == {"verse_key": "1:5", "why": "w" * 31}
    notes = _outline_notes(content)
    assert any("the first reply was nearer its limits" in note for note in notes)
    assert any(
        "kept outside a limit: listen_for item 1's why is 31 characters, 1 over the limit of 30" in note
        for note in notes
    )


def test_a_shorter_reason_from_the_other_reply_is_used(seeded):
    first, second = good_outline(), good_outline()
    first["listen_for"][1]["why"] = "w" * 45
    second["listen_for"][0]["why"] = "v" * 45  # as far out as the first: the later reply is used
    primers, _, _ = build(seeded, llm=FakeLLM(outline=[first, second]), languages=("en",))
    content = primers["en"].content
    assert content["listen_for"] == [
        {"verse_key": "1:5", "why": "[why 1]"}, {"verse_key": "2:2", "why": "[why 2]"},
    ]
    assert _outline_notes(content) == [] and content["report"]["dropped"] == []


def test_a_reason_far_over_its_limit_is_dropped_only_while_two_verses_remain(seeded):
    three = good_outline(listen_for=3)
    three["listen_for"][1]["why"] = "w" * 37
    primers, _, _ = build(seeded, llm=FakeLLM(outline=[three]), languages=("en",))
    content = primers["en"].content
    assert [item["verse_key"] for item in content["listen_for"]] == ["1:5", "2:5"]
    assert any(
        d["item"] == "listen_for 2:2" and "37 characters, 7 over the limit of 30" in d["reason"]
        for d in content["report"]["dropped"]
    )

    # With two verses the long reason stays, because a night needs its listen-for verses.
    two = good_outline()
    two["listen_for"][1]["why"] = "w" * 37
    primers, _, _ = build(seeded, llm=FakeLLM(outline=[two]), languages=("en",), force=True)
    content = primers["en"].content
    assert [len(item["why"]) for item in content["listen_for"]] == [7, 37]
    assert any("listen_for item 2's why is 37 characters, 7 over" in note for note in _outline_notes(content))
    assert not any(d["stage"] == "outline" for d in content["report"]["dropped"])


def test_a_second_outline_request_that_fails_falls_back_to_the_first_reply(seeded):
    first = good_outline()
    first["listen_for"][0]["why"] = "w" * 33
    primers, _, _ = build(seeded, llm=FakeLLM(outline=[first, LLMError("no reply")]), languages=("en",))
    content = primers["en"].content
    assert primers["en"].status == Primer.READY and content["listen_for"][0]["why"] == "w" * 33
    assert any("the second request failed" in note for note in _outline_notes(content))


# -- how long a quote may be ----------------------------------------------------


def _shows(prompt: str, passage) -> bool:
    """True when a Prompt 2 request shows this passage."""
    return quotes.split_sentences(passage.text)[0].strip()[:60] in prompt


def _length(passage, numbers) -> int:
    return checks.quote_chars(quotes.split_sentences(passage.text), numbers)


def _lesson_notes(content) -> list[str]:
    return [n["note"] for n in content["report"]["notes"] if n["stage"] == "lesson"]


def test_a_long_lesson_is_passed_over_for_a_short_one_in_the_next_passage(seeded):
    long_one, short_one = main_passage(), chain_passage()
    assert _length(long_one, [1]) > checks.LESSON.max_chars > _length(short_one, [2, 3])

    def quote(prompt):
        if "Purpose: lesson on a verse" in prompt:
            return quote_reply(prompt, sentences=[1] if _shows(prompt, long_one) else [2, 3])
        return quote_reply(prompt)

    qaf = FakeQaf([long_one, short_one])
    primers, qaf, llm = build(seeded, qaf=qaf, llm=FakeLLM(quote=quote), languages=("en",))
    content = primers["en"].content
    assert content["lesson"]["passage_id"] == short_one.id and content["lesson"]["verse_key"] == "1:5"
    assert _lesson_notes(content) == [] and content["report"]["searches"]["lesson"] == 1
    # One sentence cannot be cut down, so the long answer was not asked for again.
    lesson_prompts = [p for p in llm.prompts("quote") if "Purpose: lesson on a verse" in p]
    assert len(lesson_prompts) == 2 and not any("Your previous answer" in p for p in lesson_prompts)
    # The passage that was read and not used is not stored.
    assert seeded.get(Passage, long_one.id) is None or any(
        q["passage_id"] == long_one.id for _, q, _ in checks.iter_quotes(content)
    )


def test_a_long_lesson_is_kept_when_nothing_shorter_is_usable(seeded):
    passage = main_passage()
    chars = _length(passage, [1])

    def quote(prompt):
        if "Purpose: lesson on a verse" in prompt:
            return quote_reply(prompt, sentences=[1])
        return quote_reply(prompt)

    primers, _, _ = build(seeded, llm=FakeLLM(quote=quote), languages=("en",))
    content = primers["en"].content
    # Both listen-for verses were tried before the long one was settled for.
    assert content["report"]["searches"]["lesson"] == 2
    assert content["lesson"]["sentences"] == [1] and content["lesson"]["verse_key"] == "1:5"
    assert _lesson_notes(content) == [
        f"1:5: the lesson quotation is {chars} characters, {chars - 450} over the limit of 450, "
        "kept because no shorter usable one was found"
    ]


def test_several_sentences_over_the_limit_are_asked_for_again_with_the_figures(seeded):
    passage = main_passage()
    chars = _length(passage, [1, 2])
    answers = iter([[1, 2], [2, 3]])

    def quote(prompt):
        if "Purpose: lesson on a verse" in prompt:
            return quote_reply(prompt, sentences=next(answers))
        return quote_reply(prompt)

    primers, _, llm = build(seeded, llm=FakeLLM(quote=quote), languages=("en",))
    content = primers["en"].content
    assert content["lesson"]["sentences"] == [2, 3] and _lesson_notes(content) == []
    retry = [p for p in llm.prompts("quote") if "Purpose: lesson on a verse" in p][1]
    assert f"{chars} characters, {chars - 450} over the limit of 450 for a lesson" in retry
    assert "choose fewer of them" in retry
    # Prompt 2 shows each sentence's length and says what to stay within.
    assert f"1. ({_length(passage, [1])} characters) " in retry
    assert "at most 450 characters" in retry


def test_a_theme_quote_over_its_limit_is_dropped(seeded, monkeypatch):
    from dataclasses import replace

    chars = _length(main_passage(), [2, 3])
    monkeypatch.setattr(checks, "THEME", replace(checks.THEME, aim_chars=200, max_chars=200))
    primers, _, llm = build(seeded, languages=("en",))
    content = primers["en"].content
    assert all(theme["deeper"] == [] for theme in content["themes"])
    assert content["lesson"]  # the lesson's own limit is untouched
    reasons = [d["reason"] for d in content["report"]["dropped"] if d["stage"] == "deeper"]
    assert reasons and all(
        reason == f"its shortest usable quotation is {chars} characters of Arabic; the limit for a theme is 200"
        for reason in reasons
    )


def test_a_dictionary_passage_that_defines_the_word_is_preferred(seeded):
    first, second = main_passage(), chain_passage()

    def quote(prompt):
        if "Purpose: dictionary entry for a word" in prompt:
            topic = "definition" if _shows(prompt, second) else "meaning"
            return quote_reply(prompt, sentences=[2], topic=topic)
        return quote_reply(prompt)

    qaf = FakeQaf([first, second])
    primers, _, llm = build(seeded, qaf=qaf, llm=FakeLLM(quote=quote), languages=("en",))
    assert primers["en"].content["word"]["passage_id"] == dictionary_passage(second).id
    assert len([p for p in llm.prompts("quote") if "Purpose: dictionary entry" in p]) == 2

    # A defining passage found first ends the looking.
    primers, _, llm = build(seeded, qaf=FakeQaf([second, first]), llm=FakeLLM(quote=quote),
                            languages=("en",), force=True)
    assert primers["en"].content["word"]["passage_id"] == dictionary_passage(second).id
    assert len([p for p in llm.prompts("quote") if "Purpose: dictionary entry" in p]) == 1


# -- why it was revealed --------------------------------------------------------


def _occasion_prompts(llm) -> list[str]:
    return [p for p in llm.prompts("quote") if "Purpose: occasion of revelation" in p]


def test_no_model_call_is_spent_on_passages_that_do_not_quote_the_verse(seeded):
    # The occasions search returns a passage, but it is not an entry on either verse.
    qaf = FakeQaf(entries=[main_passage()])
    primers, qaf, llm = build(seeded, qaf=qaf, languages=("en",))
    content = primers["en"].content
    sources = get_sources()
    assert content["occasions"] == [] and _occasion_prompts(llm) == []
    assert len(qaf.searches_for(sources.occasions_author.book_id)) == 2
    notes = [n["note"] for n in content["report"]["notes"] if n["stage"] == "occasions"]
    assert len(notes) == 2 and all("none of the 1 passages" in note for note in notes)
    assert all("holds an entry on this verse" in note for note in notes)
    assert not any(d["stage"] == "occasions" for d in content["report"]["dropped"])


def test_the_entry_on_the_verse_is_picked_whatever_its_place_in_the_results(seeded):
    entries = [main_passage(), entry_on("2:2"), chain_passage(), entry_on("1:5")]
    primers, _, llm = build(seeded, qaf=FakeQaf(entries=entries), languages=("en",))
    occasions = primers["en"].content["occasions"]
    assert [(o["verse_key"], o["passage_id"]) for o in occasions] == [
        ("1:5", entry_on("1:5").id), ("2:2", entry_on("2:2").id),
    ]
    assert len(_occasion_prompts(llm)) == 2  # one passage read for each verse, not four


class _Verse15:
    text_simple, number = NEUTRAL_VERSES["1:5"], 5


class _Verse22:
    text_simple, number = NEUTRAL_VERSES["2:2"], 2


def test_only_the_opening_words_with_the_verses_own_number_make_an_entry():
    from dataclasses import replace

    from app.pipeline import occasions

    entry = entry_on("1:5")
    assert occasions.entry_at(_Verse15, entry.text) is not None
    # The same words with another verse's number beside them: an entry on some other verse
    # (two verses can open with the same words).
    other = replace(entry, text=entry.text.replace("[5]", "[99]", 1))
    assert occasions.entry_at(_Verse15, other.text) is None
    # A report's own running number is not a verse number.
    numbered = replace(entry, text=entry.text.replace("[5]", "«5» -", 1))
    assert occasions.entry_at(_Verse15, numbered.text) is None
    # The verse recited inside some report, with no heading, is not its entry either.
    recited = replace(entry, text=f"{main_passage().text} {NEUTRAL_VERSES['1:5']}")
    assert occasions.entry_at(_Verse15, recited.text) is None
    assert occasions.report_passages([other, main_passage(), recited, numbered, entry], _Verse15) == [entry]
    assert occasions.opening_query(_Verse15) == " ".join(NEUTRAL_VERSES["1:5"].split()[:6])


def _two_entries():
    """One passage holding the entry on 1:5 and, after it, the entry on 2:2."""
    from dataclasses import replace

    first, second = entry_on("1:5"), entry_on("2:2", chain_passage())
    return replace(first, text=f"{first.text}\n{second.text}")


def test_an_entry_runs_from_its_heading_to_the_next_heading():
    from app.pipeline import occasions

    passage = _two_entries()
    sentences = quotes.split_sentences(passage.text)
    assert "".join(sentences) == passage.text
    first = occasions.entry_at(_Verse15, passage.text)
    second = occasions.entry_at(_Verse22, passage.text)
    start, end = occasions.entry_sentences(sentences, first)
    assert start == 1 and occasions.entry_sentences(sentences, second) == (end + 1, len(sentences))
    assert occasions.outside_entry([1, 2], sentences, first) == []
    assert occasions.outside_entry([end, end + 1], sentences, first)  # runs into the next entry
    assert occasions.outside_entry([1, 2], sentences, second)  # the entry before: another verse
    assert occasions.outside_entry([end + 1, end + 2], sentences, second) == []


def test_a_report_from_a_neighbouring_entry_is_refused(seeded):
    # The model answers with sentences 1 and 2 for both verses; they are the entry on 1:5.
    passage = _two_entries()
    primers, _, llm = build(seeded, qaf=FakeQaf(entries=[passage]), languages=("en",))
    content = primers["en"].content
    assert [o["verse_key"] for o in content["occasions"]] == ["1:5"]
    retries = [p for p in _occasion_prompts(llm) if "Your previous answer" in p]
    assert len(retries) == 1 and "are not inside this verse's own entry" in retries[0]
    assert any(
        d["stage"] == "occasions" and d["item"] == "2:2" and "failed its checks twice" in d["reason"]
        for d in content["report"]["dropped"]
    )


# -- Urdu: what may look like Quran text ----------------------------------------


def _urdu_word_with_marks() -> tuple[str, str]:
    """A word of the saved passage's own commentary, plain and with a mark on every letter.

    It stands in for an Urdu word the model chose to write with vowel marks.
    It is taken from a sentence no test quotes, so it is in no quotation.
    """
    from app.pipeline import arabic

    sentences = quotes.split_sentences(main_passage().text)
    quoted = {arabic.keyboard_plain(t.text) for s in sentences[:3] for t in arabic.tokens(s)}
    plain = next(
        arabic.letters(t.text) for t in arabic.tokens(sentences[4])
        if len(arabic.letters(t.text)) >= 4 and arabic.keyboard_plain(t.text) not in quoted
    )
    return plain, "".join(letter + "ْ" for letter in plain)


def test_latin_letters_in_urdu_strings_are_asked_about_once(seeded):
    calls = {"n": 0}

    def strings(prompt):
        calls["n"] += 1
        reply = strings_reply(prompt)
        if calls["n"] == 1:
            reply[-1]["text"] += " (sabr)"
        return reply

    primers, _, llm = build(seeded, llm=FakeLLM(strings=strings))
    assert llm.count("strings") == 2 and "leave none in Latin letters" in llm.prompts("strings")[1]
    assert primers["ur"].content["word"]["why"] == urdu_text(10)
    assert "In Urdu, write every word in Urdu script" in llm.prompts("strings")[0]


def _strings_with(written_by_try: dict[int, str], position: int = 1):
    """A Prompt 3 fake: on each numbered try, ``written`` is added to the string at ``position``."""
    calls = {"n": 0}

    def strings(prompt):
        calls["n"] += 1
        reply = strings_reply(prompt)
        written = written_by_try.get(calls["n"])
        if written:
            reply[position]["text"] = f"[اردو] {written}"
        return reply

    return strings


def test_an_urdu_string_with_a_vocalised_word_is_asked_about_once_and_then_fails(seeded):
    # One word with its vowel marks, in each kind of string Prompt 3 returns.
    from app.pipeline import arabic, translate

    plain, marked = _urdu_word_with_marks()
    assert arabic.is_vocalised(marked) and not arabic.is_vocalised(plain)
    english, _, _ = build(seeded, languages=("en",))
    ids = [item["id"] for item in translate.collect_strings(english["en"].content)]
    assert {i.split(".")[-1] for i in ids} == {"summary", "title", "gist", "why"} and "word.why" in ids

    for position, string_id in enumerate(ids):
        llm = FakeLLM(strings=_strings_with({1: marked, 2: marked}, position))
        with pytest.raises(PipelineError, match="vowel marks or inside ornate brackets") as failure:
            build(seeded, llm=llm)
        assert f"(failed: {string_id})" in str(failure.value)
        assert llm.count("strings") == 2 and "without Arabic vowel marks" in llm.prompts("strings")[1]
    # Nothing was repaired and nothing was saved: only the English primer is stored.
    assert [p.language for p in seeded.scalars(select(Primer))] == ["en"]


def test_an_urdu_string_put_right_on_the_second_try_is_used(seeded):
    plain, marked = _urdu_word_with_marks()
    for written in (marked, f"﴿{plain}﴾", f"{marked} {marked}"):
        llm = FakeLLM(strings=_strings_with({1: written}))
        primers, _, llm = build(seeded, llm=llm, force=True)
        urdu = primers["ur"].content
        assert llm.count("strings") == 2 and primers["ur"].status == Primer.READY
        assert urdu["themes"][0]["title"] == urdu_text(2)
        assert [f["item"] for f in urdu["report"]["failed_checks"] if f["stage"] == "translate"] == ["strings"]
        assert urdu["report"]["notes"] == []


def test_of_two_urdu_replies_the_one_free_of_quran_signs_is_kept(seeded):
    # The first reply has a smaller fault (a Latin word); the second is written like Quran text.
    _, marked = _urdu_word_with_marks()
    llm = FakeLLM(strings=_strings_with({1: "(sabr)", 2: marked}))
    primers, _, llm = build(seeded, llm=llm)
    urdu = primers["ur"].content
    assert llm.count("strings") == 2 and primers["ur"].status == Primer.READY
    assert urdu["themes"][0]["title"] == "[اردو] (sabr)"
    assert any("kept with these faults for review" in n["note"] for n in urdu["report"]["notes"])
    stored = {p.passage_id: list(p.sentences) for p in seeded.scalars(select(Passage))}
    assert checks.content_problems(urdu, stored, language="ur") == []


def test_arabic_written_out_as_quran_text_in_urdu_strings_fails_the_translation(seeded):
    plain, marked = _urdu_word_with_marks()
    for written in (f"﴿{plain}﴾", f"{marked} {marked}"):
        def strings(prompt, written=written):
            reply = strings_reply(prompt)
            reply[2]["text"] = f"[اردو] {written}"
            return reply

        llm = FakeLLM(strings=strings)
        with pytest.raises(PipelineError, match="vowel marks or inside ornate brackets"):
            build(seeded, llm=llm, force=True)
        assert llm.count("strings") == 2
    # The English primer is saved; no Urdu one is.
    assert [p.language for p in seeded.scalars(select(Primer))] == ["en"]


def test_a_vocalised_urdu_word_in_a_quote_translation_is_saved_without_its_marks(seeded):
    plain, marked = _urdu_word_with_marks()
    llm = FakeLLM(quote_translation=[{"quote_translation": f"[اردو] {marked} [اردو]"}])
    primers, _, llm = build(seeded, llm=llm)
    urdu = primers["ur"].content
    assert all(q["quote_translation"] == f"[اردو] {plain} [اردو]" for _, q, _ in checks.iter_quotes(urdu))
    assert any("carry Arabic vowel marks" in p for p in llm.prompts("quote_translation"))
    assert any("kept with this fault for review" in n["note"] for n in urdu["report"]["notes"])
    stored = {p.passage_id: list(p.sentences) for p in seeded.scalars(select(Passage))}
    assert checks.content_problems(urdu, stored, language="ur") == []


def test_two_vocalised_words_the_quote_does_not_hold_are_refused_in_urdu(seeded):
    _, marked = _urdu_word_with_marks()
    llm = FakeLLM(quote_translation=[{"quote_translation": f"[اردو] {marked} {marked} [اردو]"}])
    primers, _, llm = build(seeded, llm=llm)
    urdu = primers["ur"].content
    assert urdu["lesson"] is None and urdu["occasions"] == []
    assert any("do not stand in the Arabic quotation" in p for p in llm.prompts("quote_translation"))
    assert primers["en"].content["lesson"] and primers["ur"].status == Primer.READY


def test_a_small_honorific_sign_in_an_urdu_quote_is_asked_about_even_when_the_arabic_has_it(seeded):
    sign = "ؐ"
    llm = FakeLLM(quote_translation=[{"quote_translation": f"[اردو]{sign}"}])
    primers, _, llm = build(seeded, llm=llm)
    urdu = primers["ur"].content
    retries = [p for p in llm.prompts("quote_translation") if "Your previous answer" in p]
    assert retries and all("even where the Arabic uses the sign" in p for p in retries)
    assert urdu["lesson"]["quote_translation"] == f"[اردو]{sign}"  # kept, and flagged for review
    assert any("kept with this fault for review" in n["note"] for n in urdu["report"]["notes"])
    # The Urdu request carries the Urdu rules; they are no part of an English one.
    assert "Write an honorific out in words" in llm.prompts("quote_translation")[0]


# -- search phrases -------------------------------------------------------------


def test_a_search_phrase_a_word_over_is_asked_about_then_used(seeded):
    from tests.helpers_pipeline import phrases_reply

    def phrases(prompt):
        reply = phrases_reply(prompt)
        reply[1]["query_ar"] = " ".join(["phrase"] * 11)  # one word over, both times
        reply[2]["query_ar"] = " ".join(["phrase"] * 20)  # far over: no query at all
        return reply

    primers, qaf, llm = build(seeded, llm=FakeLLM(phrases=phrases), languages=("en",))
    content = primers["en"].content
    assert llm.count("phrases") == 2
    assert "theme 2's phrase is 11 words, 1 over; it must be 4 to 10" in llm.prompts("phrases")[1]
    assert content["themes"][1]["deeper"] and content["themes"][2]["deeper"] == []
    assert content["report"]["searches"]["deeper"] == 2
    assert any("theme 2: its search phrase is 11 words" in n["note"] for n in content["report"]["notes"])
    assert any(
        d["item"] == "theme 3" and "no usable search phrase" in d["reason"] for d in content["report"]["dropped"]
    )


# -- plain spelling of the model's own lines ------------------------------------


def test_plain_latin_takes_the_marks_of_a_transliteration_off_latin_letters():
    from app.pipeline.build import plain_latin

    assert plain_latin("All\u0101h, Rama\u1e0d\u0101n, \u1e24ajj, \u1e63abr") == "Allah, Ramadan, Hajj, sabr"
    assert plain_latin("Qur\u02be\u0101n and Ka\u02bfbah") == "Qur'an and Ka'bah"
    # Text that is already plain, and letters that are not Latin, pass untouched.
    for text in ("Allah's plan (2:30)", verse_text("1:5"), URDU_SUMMARY, "[\u0627\u0653 \u0623]"):
        assert plain_latin(text) == text


def test_the_models_own_lines_are_stored_plain_but_prompts_see_them_as_written(seeded):
    outline = good_outline()
    outline["summary"] = outline["summary"].replace("[summary placeholder]", "[All\u0101h placeholder]")
    outline["themes"][0]["title"] = "[Rama\u1e0d\u0101n title]"
    outline["themes"][0]["gist"] = "[\u1e63abr gist]"
    outline["listen_for"][0]["why"] = "[why All\u0101h]"
    llm = FakeLLM(
        outline=[outline],
        word=[{"verse_key": "2:2", "position": 2, "why": "[why \u1e63abr]"}],
    )
    primers, _, llm = build(seeded, llm=llm, languages=("en", "ur"))
    content = primers["en"].content

    assert content["summary"].startswith("[Allah placeholder]")
    assert content["themes"][0]["title"] == "[Ramadan title]"
    assert content["themes"][0]["gist"] == "[sabr gist]"
    assert content["listen_for"][0]["why"] == "[why Allah]"
    assert content["word"]["why"] == "[why sabr]"
    # The stages after the outline read it as the model wrote it, so storing
    # the plain spelling changes no later prompt (and no saved search).
    assert any("[Rama\u1e0d\u0101n title]" in p for p in llm.prompts("phrases"))
    # The translation is made from the stored English.
    (strings_prompt,) = llm.prompts("strings")
    assert "[Ramadan title]" in strings_prompt and "Rama\u1e0d" not in strings_prompt


# -- the in-depth summary and the quiz ------------------------------------------


def _urdu_quiz(prompt: str) -> bool:
    """Whether a second-pass request is about the translated quiz (its options are in Urdu)."""
    return "[درست" in prompt


def test_both_new_parts_are_made_in_english_and_carried_into_urdu_by_code(seeded):
    primers, _, llm = build(seeded)
    english, urdu = primers["en"].content, primers["ur"].content

    sections = english["detail"]["sections"]
    assert [(s["from_key"], s["to_key"]) for s in sections] == DETAIL_SPANS
    assert checks.part_problems(english) == [] and checks.part_problems(urdu, language="ur") == []
    questions = english["quiz"]
    assert [(q["from_key"], q["to_key"]) for q in questions] == QUIZ_SPANS
    for number, question in enumerate(questions, start=1):
        assert checks.QUIZ_ID.match(question["id"]) and len(question["options"]) == 3
        assert question["options"][question["answer"] - 1] == f"[right {number}]"  # placed by code
    assert len({q["answer"] for q in questions}) > 1

    # Urdu: the keys, the ids and the answers are copied; only the strings are new.
    copied = ("id", "answer", "from_key", "to_key")
    assert [[q[k] for k in copied] for q in urdu["quiz"]] == [[q[k] for k in copied] for q in questions]
    assert all(q["options"][q["answer"] - 1].startswith("[درست") for q in urdu["quiz"])
    assert [(s["from_key"], s["to_key"]) for s in urdu["detail"]["sections"]] == DETAIL_SPANS
    assert urdu["detail"]["sections"][0]["heading"] != sections[0]["heading"]
    for prompt in llm.prompts("detail_strings") + llm.prompts("quiz_strings"):
        assert "quiz-" not in prompt and '"answer"' not in prompt  # the translator never sees them

    # One request each, and the quiz is read three times: labelled in English,
    # answered beside the other translation, and answered again in Urdu.
    assert [llm.count(kind) for kind in ("detail", "quiz", "detail_strings", "quiz_strings")] == [1, 1, 1, 1]
    assert llm.count("quiz_check") == 3
    checked = llm.prompts("quiz_check")
    assert is_labelled_check(checked[0]) and not is_labelled_check(checked[1]) and not _urdu_quiz(checked[1])
    assert _urdu_quiz(checked[2])
    assert all("[explanation" not in prompt for prompt in checked)
    # The verses a question cites travel with the primer, so the page can show them.
    assert {"1:2", "1:6", "2:4"} <= set(bundles.shown_verse_keys(english))


def test_a_summary_that_fails_twice_is_left_out_and_the_night_is_still_made(seeded):
    untiled = good_detail(spans=[("1:1", "1:6"), ("2:1", "2:3"), ("2:4", "2:5")])
    primers, _, llm = build(seeded, llm=FakeLLM(detail=[untiled]))
    english, urdu = primers["en"].content, primers["ur"].content
    assert primers["en"].status == primers["ur"].status == "ready"
    assert "detail" not in english and "detail" not in urdu and len(english["quiz"]) == 4
    assert llm.count("detail") == 2 and llm.count("detail_strings") == 0
    assert [f["attempt"] for f in english["report"]["failed_checks"] if f["stage"] == "detail"] == [1, 2]
    assert any(d["stage"] == "detail" for d in english["report"]["dropped"])


def test_a_model_error_in_an_optional_part_never_fails_the_night(seeded):
    primers, _, _ = build(seeded, llm=FakeLLM(detail=[LLMError("[down]")], quiz=[LLMError("[down]")]))
    english = primers["en"].content
    assert primers["en"].status == "ready" and "detail" not in english and "quiz" not in english
    assert list(english)[-2:] == ["occasions", "report"]
    assert checks.part_problems(english) == []


def test_a_question_the_second_pass_refuses_is_dropped_and_said_so(seeded):
    refuse = lambda prompt: quiz_check_reply(  # noqa: E731
        prompt, {2: {"kind": "words"}} if is_labelled_check(prompt) else None
    )
    primers, _, llm = build(seeded, llm=FakeLLM(quiz_check=refuse))
    english = primers["en"].content
    assert [q["from_key"] for q in english["quiz"]] == ["1:2", "2:2", "2:4"]
    assert [q["id"] for q in primers["ur"].content["quiz"]] == [q["id"] for q in english["quiz"]]
    dropped = [d["reason"] for d in english["report"]["dropped"] if d["stage"] == "quiz"]
    assert len(dropped) == 1 and "1:5" in dropped[0] and "words" in dropped[0]
    assert llm.count("quiz") == 1  # three sound questions are enough: no second request


def test_a_question_whose_answer_fails_beside_the_other_translation_is_dropped_everywhere(seeded):
    def reader(prompt):
        second_reading = not is_labelled_check(prompt) and not _urdu_quiz(prompt)
        return quiz_check_reply(prompt, {3: {"answer": 0}} if second_reading else None)

    primers, _, _ = build(seeded, llm=FakeLLM(quiz_check=reader))
    english, urdu = primers["en"].content, primers["ur"].content
    assert [q["from_key"] for q in english["quiz"]] == ["1:2", "1:5", "2:4"]
    assert [q["id"] for q in urdu["quiz"]] == [q["id"] for q in english["quiz"]]
    reason = next(d["reason"] for d in english["report"]["dropped"] if d["stage"] == "quiz")
    assert "2:2" in reason and "read beside the" in reason


def test_fewer_than_three_sound_questions_after_a_second_try_means_no_quiz(seeded):
    refuse = lambda prompt: quiz_check_reply(  # noqa: E731
        prompt, {1: {"kind": "ruling"}, 4: {"labels": ["made_up", "made_up", "made_up"]}}
    )
    primers, _, llm = build(seeded, llm=FakeLLM(quiz_check=refuse))
    english = primers["en"].content
    assert primers["en"].status == "ready" and "quiz" not in english and "detail" in english
    assert "quiz" not in primers["ur"].content and llm.count("quiz") == 2 and llm.count("quiz_strings") == 0
    assert "Problems found" in llm.prompts("quiz")[1] or "ruling" in llm.prompts("quiz")[1]


def test_an_urdu_question_its_reader_cannot_settle_is_dropped_from_the_urdu_quiz_only(seeded):
    reader = lambda prompt: quiz_check_reply(  # noqa: E731
        prompt, {2: {"answer": 0}} if _urdu_quiz(prompt) else None
    )
    primers, _, _ = build(seeded, llm=FakeLLM(quiz_check=reader))
    english, urdu = primers["en"].content, primers["ur"].content
    assert len(english["quiz"]) == 4 and [q["from_key"] for q in urdu["quiz"]] == ["1:2", "2:2", "2:4"]
    assert checks.part_problems(urdu, language="ur") == []
    assert any(d["stage"] == "quiz_check" for d in urdu["report"]["dropped"])


def test_urdu_parts_that_break_the_urdu_rules_are_left_out_of_the_urdu_primer_only(seeded):
    latin = lambda prompt: [  # noqa: E731
        {"id": item["id"], "text": "[not Urdu]"} for item in items_in(prompt)
    ]
    primers, _, llm = build(seeded, llm=FakeLLM(detail_strings=latin, quiz_strings=latin))
    english, urdu = primers["en"].content, primers["ur"].content
    assert primers["ur"].status == "ready" and "detail" in english and "quiz" in english
    assert "detail" not in urdu and "quiz" not in urdu
    assert llm.count("detail_strings") == 2  # asked once more before it is given up

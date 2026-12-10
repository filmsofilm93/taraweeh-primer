"""The pipeline end to end, with a fake Qaf and a fake model. No network."""

from __future__ import annotations

import json
import re

import pytest
from sqlalchemy import select

from app import quotes, versions
from app.models import Passage, Primer
from app.pipeline import PipelineError, build_range, checks, current_primer_key
from app.pipeline.quoting import SEARCH_LIMITS, Report, SearchBudget
from app.pipeline.translate import collect_strings, ids_problem
from app.providers.types import LLMError, QafBudgetReached
from app.sources import get_sources
from tests.helpers_pipeline import (
    FROM_KEY,
    TO_KEY,
    FakeLLM,
    FakeQaf,
    chain_passage,
    good_outline,
    main_passage,
    other_author,
    quote_reply,
    seed_verses,
    strings_reply,
)

ARABIC = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")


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
        "occasions", "report",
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


def test_stored_primers_hold_no_arabic(seeded):
    primers, _, _ = build(seeded)
    for primer in primers.values():
        assert not ARABIC.search(json.dumps(primer.content, ensure_ascii=False))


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
    assert urdu["summary"] == "[urdu summary one]\n\n[urdu summary two]"
    assert urdu["themes"][0]["title"] == "[urdu placeholder for theme.1.title]"
    assert urdu["listen_for"][1]["why"] == "[urdu placeholder for listen.2.why]"
    assert urdu["word"]["why"] == "[urdu placeholder for word.why]"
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
    assert qaf.fetches == [(source.id, 5)]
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
    assert qaf.searches[0]["query"] == "[verse 1:5]"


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
    quote = quotes.slice_quote(sentences, [4]).text
    found = arabic.tokens(quote)
    cut = quote[found[2].start : found[4].end]
    typed = " ".join(arabic.letters(t.text) for t in found[2:5])  # the same words, marks dropped
    assert typed != cut

    def english(prompt):
        return quote_reply(prompt, sentences=[4], quote_translation=f"[it says] {typed} [and more]")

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
    assert {h["stage"] for h in hits} == {"lesson", "deeper", "word"}  # never "occasions"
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
    lesson = [s for s in qaf.searches if s["book_ids"] == tafsir and s["query"].startswith("[verse")]
    deeper = [s for s in qaf.searches if s["book_ids"] == tafsir and "search phrase" in s["query"]]
    assert len(lesson) == 3 and len(deeper) == 5
    assert len(qaf.searches_for(sources.dictionary_author.book_id)) == 1
    assert len(qaf.searches_for(sources.occasions_author.book_id)) == 3
    assert len(qaf.searches) == 12 == sum(SEARCH_LIMITS.values())
    assert primers["en"].content["report"]["searches"] == SEARCH_LIMITS


def test_the_search_budget_refuses_a_search_past_its_limit():
    qaf, report = FakeQaf(), Report()
    budget = SearchBudget(qaf, report)
    for feature, limit in SEARCH_LIMITS.items():
        for _ in range(limit + 2):
            budget.search(feature, "[query]")
        assert budget.left(feature) == 0
    assert len(qaf.searches) == 12 and report.searches == SEARCH_LIMITS
    assert len(budget.search("lesson", "[query]")) == 0 and len(qaf.searches) == 12
    long_query = "x" * 5000
    SearchBudget(qaf, Report()).search("word", long_query)
    assert len(qaf.searches[-1]["query"]) == 2000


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
    assert qaf.searches[0]["query"] == "[verse 1:5] [surah 1 name] 5"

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
    assert urdu["word"] == {"verse_key": "2:2", "position": 2, "why": "[urdu placeholder for word.why]"}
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

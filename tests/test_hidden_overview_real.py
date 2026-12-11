"""The shipped nights' short summaries and gists under the hide list.

Everything here is a real stored file: the bundles in ``data/primers/``, the
Quran and the two translations in ``data/qul/``, and ``data/hidden.txt`` as
it stands. No text is typed: the tests compare ids, counts and strings read
from the bundles.

* The sentence splitter of ``app/hidden.py`` on what is really stored: two
  paragraphs a night in each language, the same number of sentences in the
  English and the Urdu paragraph (which is how a reader finds the Urdu
  sentence that belongs to an English one), every paragraph exactly its
  sentences with one space between them, and no id used twice.
* For every shipped night, in English and in Urdu, on a reader's page and on
  the prep sheet: the summary is the stored sentences less the listed ones,
  and each theme has its stored gist unless the list names it. What should
  be shown is worked out here from the bundle, without ``shown_brief``.
* The page and ``scripts/check_bundles.py`` build the same ids: with every id
  the script prints listed, a night shows no summary and no gist at all.
"""

from __future__ import annotations

import re

import pytest

from app import hidden
from app.pipeline import bundles
from app.pipeline import detail as detail_stage
from app.viewmodel import build_night
from tests import helpers_reader as h
from tests.helpers_quran import load_local_files

#: A stop of either language with white space after it. Enough for the shipped
#: summaries, and written apart from the app's own pattern so the two can disagree.
_AFTER_A_STOP = re.compile("(?<=[.۔])\\s+")


def _paragraphs(content: dict) -> list[str]:
    return [part.strip() for part in re.split(r"\n\s*\n", content.get("summary") or "") if part.strip()]


def _sentences(paragraph: str) -> list[str]:
    return [piece for piece in _AFTER_A_STOP.split(paragraph) if piece]


@pytest.fixture()
def shipped(session):
    """Every shipped night loaded as a first start loads it: (schedule, mosque, [(path, primer)])."""
    files = bundles.read_bundles()
    if not files:
        pytest.skip("no bundle is shipped")
    load_local_files(session)
    for _path, bundle in files:
        bundles.import_bundle(session, bundle)
    session.commit()
    mosque = h.make_mosque(session, slug="shipped", fixed_night=30)
    schedule = h.make_schedule(mosque, tonight=30)
    night_of = {(night.from_key, night.to_key): night.number for night in schedule.nights}
    nights = [
        (path, bundle["primer"], night_of[(bundle["primer"]["from_key"], bundle["primer"]["to_key"])])
        for path, bundle in files
        if (bundle["primer"]["from_key"], bundle["primer"]["to_key"]) in night_of
    ]
    return mosque, schedule, nights


def test_the_splitter_reads_every_shipped_summary_as_whole_sentences_in_both_languages():
    files = bundles.read_bundles()
    if not files:
        pytest.skip("no bundle is shipped")
    counts: dict[tuple[str, str], dict[str, list[int]]] = {}
    seen: set[str] = set()
    for path, bundle in files:
        primer = bundle["primer"]
        span = (primer["from_key"], primer["to_key"])
        paragraphs = hidden.brief_paragraphs(primer["content"]["summary"])
        assert list(paragraphs) == _paragraphs(primer["content"]), path.name
        assert len(paragraphs) == 2, path.name
        for paragraph in paragraphs:
            sentences = hidden.brief_sentences(paragraph)
            assert sentences == _sentences(paragraph), path.name
            # Taking a sentence out and joining the rest by one space loses nothing else.
            assert " ".join(sentences) == paragraph, path.name
            assert all(sentence[-1] in ".۔" for sentence in sentences), path.name
            if primer["language"] == "en":
                # The pipeline's own splitter for the longer summary agrees on the English.
                assert sentences == detail_stage.sentences(paragraph), path.name
            for sentence in sentences:
                own_id = hidden.brief_id(*span, sentence)
                assert own_id not in seen, f"{path.name}: {own_id} names two sentences"
                seen.add(own_id)
        for theme in primer["content"]["themes"]:
            own_id = hidden.gist_id(theme["from_key"], theme["to_key"], theme["gist"])
            assert own_id not in seen, f"{path.name}: {own_id} names two gists"
            seen.add(own_id)
        counts.setdefault(span, {})[primer["language"]] = [len(hidden.brief_sentences(p)) for p in paragraphs]
    # The Urdu follows the English sentence for sentence: sentence n of paragraph p is the same one in both.
    for span, by_language in counts.items():
        if {"en", "ur"} <= set(by_language):
            assert by_language["en"] == by_language["ur"], span


def test_on_every_shipped_night_the_overview_is_what_the_list_leaves(shipped, session):
    mosque, schedule, nights = shipped
    listed = hidden.hidden_ids()
    checked = hidden_sentences = hidden_gists = 0
    for path, primer, number in nights:
        content = primer["content"]
        span = (primer["from_key"], primer["to_key"])
        expected = []
        for paragraph in _paragraphs(content):
            kept = [s for s in _sentences(paragraph) if hidden.brief_id(*span, s) not in listed]
            hidden_sentences += len(_sentences(paragraph)) - len(kept)
            if kept:
                expected.append(" ".join(kept))
        gists = [
            "" if hidden.gist_id(theme["from_key"], theme["to_key"], theme["gist"]) in listed else theme["gist"].strip()
            for theme in content["themes"]
        ]
        hidden_gists += gists.count("")
        for max_duas in (7, None):  # a reader's page, and the prep sheet
            view = build_night(session, mosque, schedule, number, primer["language"], max_duas=max_duas)
            if not view.is_ready:
                continue  # a bundle made under older stage versions does not load
            checked += 1
            where = f"{path.name}, night {number}"
            assert list(view.summary) == expected, where
            assert ("summary" in view.cards) == bool(expected), where
            assert [theme.gist for theme in view.themes] == gists, where
            # A theme whose gist is hidden is still a theme, with its title and its verses.
            assert [theme.title for theme in view.themes] == [theme["title"].strip() for theme in content["themes"]], where
            assert all(theme.start is not None and theme.end is not None for theme in view.themes), where
    if not checked:
        pytest.skip("no shipped bundle loads under today's stage versions")
    # Every overview line of the list was met on some night: none is left over.
    overview_lines = [own_id for own_id in listed if own_id.startswith(("brief-", "gist-"))]
    assert hidden_sentences + hidden_gists >= len(overview_lines)


def test_the_page_and_the_bundle_check_build_the_same_ids_for_every_shipped_night(shipped, session, monkeypatch):
    from scripts import check_bundles

    mosque, schedule, nights = shipped
    checked = 0
    for path, primer, number in nights:
        result = check_bundles.Checked(
            name=path.name, from_key=primer["from_key"], to_key=primer["to_key"], language=primer["language"]
        )
        result.summary = primer["content"]["summary"]
        result.themes = primer["content"]["themes"]
        sentences = check_bundles.brief_parts(result)
        gists = check_bundles.gist_parts(result)
        assert len(gists) == len(primer["content"]["themes"]), path.name

        # Hide the second sentence and the last gist the script prints: exactly those go from the page.
        _, _, sentence_id, words = sentences[1]
        gist_number, _, _, gist_id, _, _ = gists[-1]
        monkeypatch.setattr(hidden, "hidden_ids", lambda ids=frozenset({sentence_id, gist_id}): ids)
        view = build_night(session, mosque, schedule, number, primer["language"])
        if not view.is_ready:
            continue
        checked += 1
        shown = [s for paragraph in view.summary for s in hidden.brief_sentences(paragraph)]
        assert shown == [text for _, _, _, text in sentences if text != words], path.name
        assert [theme.number for theme in view.themes if not theme.gist] == [gist_number], path.name

        # Hide every id the script prints for this bundle: nothing of the overview is left.
        everything = frozenset([own_id for _, _, own_id, _ in sentences] + [part[3] for part in gists])
        monkeypatch.setattr(hidden, "hidden_ids", lambda ids=everything: ids)
        view = build_night(session, mosque, schedule, number, primer["language"])
        assert view.summary == () and "summary" not in view.cards, path.name
        assert all(theme.gist == "" for theme in view.themes) and len(view.themes) == len(gists), path.name
    if not checked:
        pytest.skip("no shipped bundle loads under today's stage versions")

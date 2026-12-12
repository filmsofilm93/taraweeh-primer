"""The shipped nights under the shipped hide list.

Everything here is a real stored file: the bundles in ``data/primers/``, the
Quran and the two translations in ``data/qul/``, and ``data/hidden.txt`` as
it stands. No text is typed: the test compares ids, verse keys and counts.

For every shipped night, in English and in Urdu, on a reader's page (seven
du'as at most) and on the prep sheet (all of them):

* a lesson the list hides is not on the night, and the night has no lesson
  card;
* a quote "From the scholars" the list hides is under no theme and is not
  among the quotes the page shows;
* the du'a list is what the list leaves of the stored verses, with verses
  that follow one another in one surah as one du'a, and the number in the
  heading is the entries listed plus "and n more".

What the du'a list should be is worked out here from the bundle's own keys,
without the view model's helper, so the two can disagree.
"""

from __future__ import annotations

import pytest

from app import hidden
from app.pipeline import bundles
from app.viewmodel import MAX_DUAS_SHOWN, build_night
from tests import helpers_reader as h
from tests.helpers_quran import load_local_files


def _expected_entries(keys: list[str], hidden_ids: frozenset[str]) -> list[list[str]]:
    """The stored du'a verses the list leaves, neighbours in one surah together."""
    entries: list[list[str]] = []
    last: tuple[int, int] | None = None
    for key in dict.fromkeys(keys):
        if "dua-" + key.replace(":", "-") in hidden_ids:
            continue  # a hidden verse also breaks a run: `last` is not moved on to it
        chapter, number = (int(part) for part in key.split(":"))
        if last == (chapter, number - 1):
            entries[-1].append(key)
        else:
            entries.append([key])
        last = (chapter, number)
    return entries


def test_on_every_shipped_night_what_the_list_hides_is_gone_and_the_duas_add_up(session):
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
    hidden_ids = hidden.hidden_ids()

    checked = 0
    for path, bundle in files:
        primer = bundle["primer"]
        number = night_of.get((primer["from_key"], primer["to_key"]))
        if number is None:
            continue  # a range of a mosque's own, not a night of the one-juz preset
        content = primer["content"]
        lesson_id = (content.get("lesson") or {}).get("id")
        stored_quotes = [
            [quote.get("id") for quote in theme.get("deeper") or []] for theme in content.get("themes") or []
        ]
        hidden_quotes = {item for theme in stored_quotes for item in theme if item in hidden_ids}
        entries = _expected_entries(list(content.get("duas") or []), hidden_ids)

        for max_duas in (MAX_DUAS_SHOWN, None):
            view = build_night(session, mosque, schedule, number, primer["language"], max_duas=max_duas)
            if not view.is_ready:
                continue  # a bundle made under older stage versions does not load
            checked += 1
            where = f"{path.name}, night {number}, {'prep sheet' if max_duas is None else 'reader'}"

            if lesson_id in hidden_ids:
                assert view.lesson is None, where
                assert "lesson" not in view.cards, where
            shown_ids = {quote.id for quote in view.quotes}
            assert not shown_ids & hidden_ids, where
            assert len(view.themes) == len(stored_quotes), where
            for theme, stored in zip(view.themes, stored_quotes):
                under_theme = [quote.id for quote in theme.quotes]
                assert not set(under_theme) & hidden_ids, where
                assert under_theme == [item for item in stored if item not in hidden_quotes], where

            if not entries:
                assert view.duas is None, where
                continue
            assert view.duas is not None, where
            listed = entries if max_duas is None else entries[:max_duas]
            assert [[verse.ref.key for verse in entry.verses] for entry in view.duas.entries] == listed, where
            assert view.duas.total == len(entries), where
            assert view.duas.total == len(view.duas.entries) + view.duas.more, where
            assert not {"dua-" + verse.ref.key.replace(":", "-") for verse in view.duas.verses} & hidden_ids, where
            # Each verse of an entry is its own verse, with its own stored words.
            assert all(verse.arabic for verse in view.duas.verses), where
            if view.shows_translation:
                assert all(verse.translation is not None for verse in view.duas.verses), where
            else:  # Arabic names no translation: each verse stands alone
                assert all(verse.translation is None for verse in view.duas.verses), where

    if not checked:
        pytest.skip("no shipped bundle loads under today's stage versions")

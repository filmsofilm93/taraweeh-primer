"""The Arabic interface words in app/strings/ (common, reader, lead).

The modules' dicts are read directly, so these tests do not depend on
app/i18n.py listing Arabic among its languages. No Quran text, hadith or
du'a is written here: the only Arabic in this file is neutral interface
punctuation and letters used to build the checks.
"""

from __future__ import annotations

import pathlib
import re
import string

import pytest

from app.strings import common, credits, day, lanterns, lead, listen, plan, progress, reader, recite, share_picture, words

MODULES = (common, reader, lead, recite, lanterns, share_picture, progress, words, listen, plan, credits, day)
IDS = [module.__name__.rsplit(".", 1)[-1] for module in MODULES]

# Latin words an Arabic string may carry: names that are Latin in the English
# string of the same key too (the Qaf service, the QUL library, an API, the
# Quran Foundation). Each must also appear in that key's English string.
LATIN_NAMES = {"Qaf", "QUL", "API", "Quran", "Foundation"}

# Kept in English on purpose, as the Urdu keeps it: the subject of an e-mail
# to whoever runs the app.
ENGLISH_ON_PURPOSE = {"reader_report_subject"}

# Arabic vowel and other marks (tashkeel): fathatan to sukun, the marks after
# it, and the superscript alef.
TASHKEEL = re.compile("[ً-ٰٟ]")
ARABIC_INDIC_DIGITS = re.compile("[٠-٩۰-۹]")
PLACEHOLDER = re.compile(r"\{[a-z_]*\}")

_FORMATTER = string.Formatter()


def placeholders(text: str) -> list[str]:
    return sorted(name for _, name, _, _ in _FORMATTER.parse(text) if name is not None)


def without_placeholders(text: str) -> str:
    return PLACEHOLDER.sub(" ", text)


def arabic_items():
    for module in MODULES:
        for key, value in module.STRINGS["ar"].items():
            yield module, key, value


@pytest.mark.parametrize("module", MODULES, ids=IDS)
def test_every_urdu_key_has_arabic(module):
    urdu, arabic = module.STRINGS["ur"], module.STRINGS["ar"]
    assert sorted(set(urdu) - set(arabic)) == []
    assert sorted(set(arabic) - set(urdu)) == []
    assert all(value.strip() for value in arabic.values())


def test_the_counts_written():
    assert len(common.STRINGS["ar"]) == 6
    assert len(reader.STRINGS["ar"]) == 243
    assert len(lead.STRINGS["ar"]) == 68


@pytest.mark.parametrize("module", MODULES, ids=IDS)
def test_arabic_keys_keep_the_english_order(module):
    english, arabic = module.STRINGS["en"], module.STRINGS["ar"]
    assert list(arabic) == [key for key in english if key in arabic]


@pytest.mark.parametrize("module", MODULES, ids=IDS)
def test_placeholders_match_english(module):
    english = module.STRINGS["en"]
    wrong = {
        key: (placeholders(english[key]), placeholders(value))
        for key, value in module.STRINGS["ar"].items()
        if placeholders(english[key]) != placeholders(value)
    }
    assert wrong == {}


def test_every_arabic_string_formats():
    for _module, key, value in arabic_items():
        values = {name: "X" for name in placeholders(value)}
        assert "{" not in value.format(**values), key
        assert "}" not in value.format(**values), key


def test_no_latin_letters_but_names_latin_in_english_too():
    problems = []
    for module, key, value in arabic_items():
        if key in ENGLISH_ON_PURPOSE:
            continue
        english = module.STRINGS["en"][key]
        for word in re.findall(r"[A-Za-z]+", without_placeholders(value)):
            if word not in LATIN_NAMES or word not in english:
                problems.append((key, word))
    assert problems == []


def test_the_english_on_purpose_line_matches_the_english():
    for key in ENGLISH_ON_PURPOSE:
        assert reader.STRINGS["ar"][key] == reader.STRINGS["en"][key]
        assert reader.STRINGS["ar"][key] == reader.STRINGS["ur"][key]


def test_no_word_carries_two_tashkeel_marks():
    problems = []
    for _module, key, value in arabic_items():
        for word in value.split():
            if len(TASHKEEL.findall(word)) >= 2:
                problems.append((key, word))
    assert problems == []


def test_arabic_punctuation():
    """The Arabic comma, semicolon and question mark, never the Latin ones."""
    problems = []
    for _module, key, value in arabic_items():
        if key in ENGLISH_ON_PURPOSE:
            continue
        text = without_placeholders(value)
        for mark in (",", ";", "?"):
            if mark in text:
                problems.append((key, mark))
    assert problems == []


def test_western_digits_as_in_the_urdu():
    problems = [key for _module, key, value in arabic_items() if ARABIC_INDIC_DIGITS.search(value)]
    assert problems == []


def test_every_arabic_string_has_arabic_letters():
    for _module, key, value in arabic_items():
        if key in ENGLISH_ON_PURPOSE or key in ("reader_quiz_score", "reader_print_what_comma"):
            continue
        assert re.search("[ء-ي]", value), key


def test_a_new_surah_line_carries_the_name_once():
    # The cover splits the line around "{name}" to mark an Arabic surah name.
    for key in (
        "reader_new_surah_one",
        "reader_new_surah_more",
        "reader_new_surah_one_past",
        "reader_new_surah_more_past",
    ):
        assert reader.STRINGS["ar"][key].count("{name}") == 1


def test_counts_that_can_be_two_or_more_than_ten_need_no_plural_noun():
    """Where the number may be 2 or above 10, the count stands apart from the noun."""
    for key in (
        "reader_verses_many",
        "reader_duas_many",
        "reader_duas_many_past",
        "reader_detail_listen_many",
        "reader_no_such_night_note",
        "lead_prep_duas_many",
    ):
        module = lead if key.startswith("lead_") else reader
        value = module.STRINGS["ar"][key]
        assert "({n})" in value or ": {n}" in value, key


def test_the_list_joiner_attaches_waw_to_the_next_item():
    assert reader.STRINGS["ar"]["reader_print_what_join"] == " و"
    assert reader.STRINGS["ar"]["reader_print_what_comma"] == "، "


def test_the_completed_khatm_is_named_the_same_on_both_pages():
    complete = reader.STRINGS["ar"]["reader_complete_heading"]
    assert f"«{complete}»" in lead.STRINGS["ar"]["lead_preview_last_tonight"]


TWO_KEYS = ("reader_detail_minutes_two", "reader_quiz_invite_two", "reader_quiz_invite_two_past")


@pytest.mark.parametrize("key", TWO_KEYS)
def test_a_count_of_two_has_its_own_line(key):
    # Arabic puts a counted noun in the dual for 2 ("دقيقتين", "سؤالان"), so the
    # pages pick a line of its own when the count is 2 (summary card, quiz invite).
    for lang in ("en", "ur", "ar"):
        assert reader.STRINGS[lang][key].strip()
        assert "{" not in reader.STRINGS[lang][key]


def test_the_pages_pick_the_line_for_two():
    root = pathlib.Path(__file__).resolve().parent.parent / "app" / "templates" / "reader"
    for name in ("_detail.html", "cards/share.html"):
        assert "'two' if count == 2" in (root / name).read_text(encoding="utf-8")
    assert "reader_detail_minutes_two" in (root / "cards" / "summary.html").read_text(encoding="utf-8")

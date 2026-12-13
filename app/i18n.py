"""Interface strings in English, Arabic and Urdu.

Only interface wording lives here. Quran text, translations and book quotes
never do: those come from the Quran sources and from Qaf. The strings
themselves are in ``app/strings/`` (common, reader, lead, language, recite,
lanterns, share_picture, progress, words, listen, plan, credits) and
merged here. A key a language does not have yet is shown in English.
"""

from __future__ import annotations

from .strings import common, credits, day, language, lanterns, lead, listen, plan, progress, reader, recite, share_picture, words

#: Every language a reader can choose, in the order they are listed for
#: people: English, then Arabic (the second language by default), then Urdu.
#: Each is named in its own words.
LANGUAGES: dict[str, str] = {"en": "English", "ar": "العربية", "ur": "اردو"}
DEFAULT_LANGUAGE = "en"
#: The language the quick switch on an English page offers. Every other
#: language's switch offers English.
SECOND_LANGUAGE = "ar"
RTL_LANGUAGES = ("ur", "ar")


def _merge(*modules) -> dict[str, dict[str, str]]:
    merged: dict[str, dict[str, str]] = {code: {} for code in LANGUAGES}
    for module in modules:
        for code, strings in module.STRINGS.items():
            merged.setdefault(code, {}).update(strings)
    return merged


STRINGS: dict[str, dict[str, str]] = _merge(
    common, reader, lead, language, recite, lanterns, share_picture, progress, words, listen, plan, credits, day
)


def pick_language(code: str | None) -> str:
    return code if code in LANGUAGES else DEFAULT_LANGUAGE


def text_dir(lang: str) -> str:
    return "rtl" if lang in RTL_LANGUAGES else "ltr"


def has_text(lang: str, key: str) -> bool:
    """True when ``lang`` has its own string for ``key`` (not the English one)."""
    return bool(STRINGS.get(lang, {}).get(key))


def t(lang: str, key: str, **values) -> str:
    """The string for ``key`` in ``lang``, falling back to English, then to the key."""
    template = STRINGS.get(lang, {}).get(key) or STRINGS[DEFAULT_LANGUAGE].get(key) or key
    return template.format(**values) if values else template

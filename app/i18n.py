"""Interface strings in English and Urdu.

Only interface wording lives here. Quran text, translations and book quotes
never do: those come from the Quran sources and from Qaf. The strings
themselves are in ``app/strings/`` (common, reader, lead) and merged here.
"""

from __future__ import annotations

from .strings import common, lead, reader

LANGUAGES: dict[str, str] = {"en": "English", "ur": "اردو"}
DEFAULT_LANGUAGE = "en"
RTL_LANGUAGES = ("ur", "ar")


def _merge(*modules) -> dict[str, dict[str, str]]:
    merged: dict[str, dict[str, str]] = {code: {} for code in LANGUAGES}
    for module in modules:
        for code, strings in module.STRINGS.items():
            merged.setdefault(code, {}).update(strings)
    return merged


STRINGS: dict[str, dict[str, str]] = _merge(common, reader, lead)


def pick_language(code: str | None) -> str:
    return code if code in LANGUAGES else DEFAULT_LANGUAGE


def text_dir(lang: str) -> str:
    return "rtl" if lang in RTL_LANGUAGES else "ltr"


def t(lang: str, key: str, **values) -> str:
    """The string for ``key`` in ``lang``, falling back to English, then to the key."""
    template = STRINGS.get(lang, {}).get(key) or STRINGS[DEFAULT_LANGUAGE].get(key) or key
    return template.format(**values) if values else template

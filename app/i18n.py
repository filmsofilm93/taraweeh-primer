"""Interface strings in English and Urdu.

Only interface wording lives here. Quran text, translations and book quotes
never do: those come from the Quran API and from Qaf.
"""

from __future__ import annotations

LANGUAGES: dict[str, str] = {"en": "English", "ur": "اردو"}
DEFAULT_LANGUAGE = "en"
RTL_LANGUAGES = ("ur", "ar")

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "app_name": "Taraweeh Primer",
        "tagline": "Tonight's taraweeh in 2 minutes",
    },
    "ur": {
        "app_name": "تراویح پرائمر",
        "tagline": "آج کی تراویح، دو منٹ میں",
    },
}


def pick_language(code: str | None) -> str:
    return code if code in LANGUAGES else DEFAULT_LANGUAGE


def text_dir(lang: str) -> str:
    return "rtl" if lang in RTL_LANGUAGES else "ltr"


def t(lang: str, key: str, **values) -> str:
    """The string for ``key`` in ``lang``, falling back to English, then to the key."""
    template = STRINGS.get(lang, {}).get(key) or STRINGS[DEFAULT_LANGUAGE].get(key) or key
    return template.format(**values) if values else template

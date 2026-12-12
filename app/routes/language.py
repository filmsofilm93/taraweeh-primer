"""Which language a page is shown in.

``?lang=en``, ``?lang=ar`` or ``?lang=ur`` chooses and is remembered in a
cookie; otherwise the cookie decides, then the browser's own preference,
then English. The reader's pages and the imam's prep sheet share this, so
the prep sheet opens in the language the lead was reading in.

Arabic is the second language: the quick switch on an English page offers
Arabic, and on every other page it offers English. The language menu
beside it lists every language (``language_choices``).
"""

from __future__ import annotations

from flask import Response, request

from ..config import get_settings
from ..i18n import DEFAULT_LANGUAGE, LANGUAGES, SECOND_LANGUAGE, pick_language, text_dir

LANGUAGE_COOKIE = "lang"
ONE_YEAR = 365 * 24 * 60 * 60


def page_language() -> tuple[str, bool]:
    """The page's language, and whether the visitor just chose it."""
    asked = request.args.get("lang")
    if asked in LANGUAGES:
        return asked, True
    remembered = request.cookies.get(LANGUAGE_COOKIE)
    if remembered in LANGUAGES:
        return remembered, False
    preferred = request.accept_languages.best_match(list(LANGUAGES))
    return pick_language(preferred or DEFAULT_LANGUAGE), False


def other_language(language: str) -> str:
    """The language the quick switch offers: Arabic on an English page, else English."""
    return SECOND_LANGUAGE if language == DEFAULT_LANGUAGE else DEFAULT_LANGUAGE


def language_choices(language: str) -> list[dict[str, object]]:
    """Every language for the menu, in order, each with its name and whether it is the page's."""
    return [
        {"code": code, "name": name, "dir": text_dir(code), "current": code == language}
        for code, name in LANGUAGES.items()
    ]


def remember_language(response: Response, language: str) -> None:
    """Keep a language the visitor just chose, for a year."""
    response.set_cookie(
        LANGUAGE_COOKIE,
        language,
        max_age=ONE_YEAR,
        samesite="Lax",
        secure=get_settings().is_production,
        httponly=True,
    )

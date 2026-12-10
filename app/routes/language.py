"""Which language a page is shown in.

``?lang=en`` or ``?lang=ur`` chooses and is remembered in a cookie; otherwise
the cookie decides, then the browser's own preference, then English. The
reader's pages and the imam's prep sheet share this, so the prep sheet opens
in the language the lead was reading in.
"""

from __future__ import annotations

from flask import Response, request

from ..config import get_settings
from ..i18n import DEFAULT_LANGUAGE, LANGUAGES, pick_language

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
    """The language the switch offers: the one the page is not in."""
    return next(code for code in LANGUAGES if code != language)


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

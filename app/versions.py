"""Stage versions and the primer key.

Raise a stage's number whenever its prompt or its logic changes. The primer
key includes every stage version, so a prompt fix can never serve a stale
primer, and two mosques reciting the same range share one primer.
"""

from __future__ import annotations

import hashlib

STAGE_VERSIONS: dict[str, int] = {
    "outline": 2,  # Prompt 1
    "lesson": 5,  # Prompt 2, lesson on a verse
    "phrases": 1,  # Prompt 4, the search phrase for each theme
    "deeper": 5,  # Prompt 2, go deeper
    "word": 5,  # Prompt 6, which word is the word of the night
    "dictionary": 1,  # Prompt 2, the word's dictionary entry
    "occasions": 5,  # Prompt 2, why it was revealed
    "duas": 2,  # Prompt 5
    "translate": 4,  # Prompts 3 and 7
    # Added on 10 Dec 2026 for the in-depth summary and the quiz. They are
    # stages of their own so that the nine above, and every model reply saved
    # for them, stayed exactly as they were.
    # Raised to 2 on 10 Dec 2026, when the rules of Prompts 8, 9 and 10 were
    # tightened after the first eight nights were read (see prompts.py).
    # Raised again that night, for the last time before every night was
    # written: a second reader for the summary (two stages of its own), no
    # line lifted from the translation, and a quiz reader that sees the whole
    # night. The nine stages above were not touched.
    "detail": 3,  # Prompt 8, the in-depth summary
    "detail_check": 1,  # Prompt 12, the second reader of the in-depth summary
    "detail_rewrite": 1,  # Prompt 13, the sections that reader faulted, written again once
    # Added on 11 Dec 2026. No prompt and no model call bears this name, so
    # no saved reply has it in its key and none was orphaned by it: it stands
    # for what code does with a summary after its mending (a sentence still
    # at fault is taken out instead of the whole summary being left out, and
    # every paragraph is stored with an id). A night stored before that could
    # hold other content, so the primer key had to change; the three stages
    # above, and the nine older ones and the quiz's, keep their numbers.
    "detail_cut": 1,  # no prompt: the summary's last step, done by code
    "quiz": 3,  # Prompt 9, the quiz
    "quiz_check": 3,  # Prompt 10, the blind second pass over the quiz
    "translate_detail": 2,  # Prompt 11, the in-depth summary in another language
    "translate_quiz": 2,  # Prompt 11, the quiz in another language
}

LANGUAGES = ("en", "ur", "ar")
SOURCE_LANGUAGE = "en"  # primers are written in English, then translated

#: Versions that one language's primers carry on top of ``STAGE_VERSIONS``.
#: Arabic was added on 12 Dec 2026 (Qasim: Arabic is the language beside
#: English; Urdu stays on offer). Its primer is translated from the English
#: one by its own rules (no translation of book quotes, no vowel marks, no
#: Quran wording typed by the model: see app/pipeline/translate.py), so a
#: change to those rules raises this number and orphans Arabic primers only.
#: The shared string above, and with it every English and Urdu key and every
#: model reply saved for them, stays exactly as it was.
LANGUAGE_VERSIONS: dict[str, dict[str, int]] = {
    "ar": {"arabic": 1},  # Prompts 3 and 11 with the Arabic rules; no Prompt 7
}


def stage_versions_string(versions: dict[str, int] | None = None) -> str:
    versions = versions or STAGE_VERSIONS
    return ".".join(f"{name}{versions[name]}" for name in sorted(versions))


def primer_stage_versions(language: str) -> str:
    """The stage string a primer of this language is made under (and keyed by).

    English and Urdu: ``stage_versions_string()``, unchanged. A language
    with versions of its own (Arabic) adds them after it.
    """
    extra = LANGUAGE_VERSIONS.get(language)
    base = stage_versions_string()
    return f"{base}.{stage_versions_string(extra)}" if extra else base


def author_set_string(author_ids: list[int] | tuple[int, ...]) -> str:
    return ",".join(str(i) for i in sorted(set(author_ids)))


def primer_key(
    from_key: str,
    to_key: str,
    language: str,
    translation_id: int,
    author_set: str,
    stage_versions: str | None = None,
) -> str:
    """The unique key of a primer: range, language, translation, authors, versions."""
    parts = [
        from_key,
        to_key,
        language,
        str(translation_id),
        author_set,
        stage_versions if stage_versions is not None else stage_versions_string(),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()

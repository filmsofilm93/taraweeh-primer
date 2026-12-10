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
}

LANGUAGES = ("en", "ur")
SOURCE_LANGUAGE = "en"  # primers are written in English, then translated


def stage_versions_string(versions: dict[str, int] | None = None) -> str:
    versions = versions or STAGE_VERSIONS
    return ".".join(f"{name}{versions[name]}" for name in sorted(versions))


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

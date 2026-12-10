"""Stage versions and the primer key.

Raise a stage's number whenever its prompt or its logic changes. The primer
key includes every stage version, so a prompt fix can never serve a stale
primer, and two mosques reciting the same range share one primer.
"""

from __future__ import annotations

import hashlib

STAGE_VERSIONS: dict[str, int] = {
    "outline": 1,  # Prompt 1
    "lesson": 3,  # Prompt 2, lesson on a verse
    "deeper": 3,  # Prompts 4 and 2, go deeper
    "word": 4,  # Prompts 6 and 2, word of the night
    "occasions": 3,  # Prompt 2, why it was revealed
    "duas": 1,  # Prompt 5
    "translate": 3,  # Prompts 3 and 7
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

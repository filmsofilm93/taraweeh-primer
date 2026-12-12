"""The primer key in use right now: range, language, translation, authors, stage versions."""

from __future__ import annotations

from .. import versions
from ..quran_meta import get_meta
from ..sources import Sources, get_sources


def pinned_author_set(sources: Sources | None = None) -> str:
    """Every pinned Qaf author (tafsir, dictionary, occasions) as the key's author set."""
    sources = sources or get_sources()
    ids = list(sources.tafsir_author_ids)
    for extra in (sources.dictionary_author, sources.occasions_author):
        if extra is not None and extra.id is not None:
            ids.append(extra.id)
    return versions.author_set_string(ids)


def normal_range(from_key: str, to_key: str) -> tuple[str, str]:
    """Both ends as plain verse keys. Raises ValueError when they are not a real range."""
    meta = get_meta()
    start, end = meta.normalize(from_key), meta.normalize(to_key)
    if meta.index(end) < meta.index(start):
        raise ValueError(f"the range ends at {end}, before it starts at {start}")
    return start, end


def current_primer_key(
    from_key: str, to_key: str, language: str, sources: Sources | None = None
) -> str:
    """The key a primer of this range and language has under today's sources and prompts."""
    sources = sources or get_sources()
    translation_id = sources.translation_id(language)
    if translation_id is None:
        raise ValueError(f"no translation is named for language {language!r}")
    return versions.primer_key(
        from_key, to_key, language, translation_id, pinned_author_set(sources),
        versions.primer_stage_versions(language),
    )

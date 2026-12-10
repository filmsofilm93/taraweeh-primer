"""Published translations: footnotes.

A translation is stored exactly as its source file has it. Some (Saheeh
International from QUL) carry the translator's footnotes inline, wrapped in
double square brackets. Pages show the text with numbered markers and list
the footnotes under it; prompts get the text without them. Nothing is
reworded: the text and each footnote are slices of the stored string.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_FOOTNOTE = re.compile(r"\[\[(.*?)\]\]", re.DOTALL)


@dataclass(frozen=True)
class TranslationText:
    segments: tuple[str, ...]  # the text between footnotes; one more than footnotes
    footnotes: tuple[str, ...]  # footnote n sits right after segments[n]

    @property
    def plain(self) -> str:
        """The translation without its footnotes."""
        text = "".join(self.segments)
        return re.sub(r"[ \t]{2,}", " ", text).strip()


def split_footnotes(text: str) -> TranslationText:
    """Split a stored translation into its text and its inline footnotes."""
    segments: list[str] = []
    footnotes: list[str] = []
    last = 0
    for match in _FOOTNOTE.finditer(text or ""):
        segments.append(text[last : match.start()])
        footnotes.append(match.group(1).strip())
        last = match.end()
    segments.append((text or "")[last:])
    return TranslationText(tuple(segments), tuple(footnotes))


def plain_text(text: str) -> str:
    return split_footnotes(text).plain

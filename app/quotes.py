"""Book quotes: split a passage into sentences and slice quotes out by number.

The model never types Arabic. It returns sentence numbers, and the code here
copies those sentences out of the stored passage, character for character.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: A sentence ends at a full stop, a question mark (Latin or Arabic), an
#: exclamation mark, the Arabic semicolon, or a line break.
_BREAK = re.compile(r"[.!?؟؛]+[\s]*|\n+[\s]*")

#: A fragment shorter than this joins the sentence before it.
MIN_SENTENCE_CHARS = 25

ELLIPSIS = "…"


def split_sentences(text: str) -> list[str]:
    """Split passage text into sentences without losing a character.

    ``"".join(split_sentences(text)) == text`` always holds: each sentence
    keeps its own closing mark and the white space after it.
    """
    pieces: list[str] = []
    last = 0
    for match in _BREAK.finditer(text):
        pieces.append(text[last:match.end()])
        last = match.end()
    if last < len(text):
        pieces.append(text[last:])

    sentences: list[str] = []
    for piece in pieces:
        if sentences and len(piece.strip()) < MIN_SENTENCE_CHARS:
            sentences[-1] += piece
        else:
            sentences.append(piece)
    # A short opening fragment has no sentence before it: join it forward.
    if len(sentences) > 1 and len(sentences[0].strip()) < MIN_SENTENCE_CHARS:
        sentences[1] = sentences[0] + sentences[1]
        del sentences[0]
    return sentences


def numbered(sentences: list[str]) -> str:
    """The sentences as the prompts show them: one per line, numbered from 1."""
    return "\n".join(f"{i}. {s.strip()}" for i, s in enumerate(sentences, start=1))


@dataclass(frozen=True)
class Quote:
    text: str  # exactly the stored sentences, joined, outer white space trimmed
    continues_before: bool  # the passage has text before the quote
    continues_after: bool  # the passage has text after the quote

    @property
    def display(self) -> str:
        """The quote with an ellipsis at each end where the passage continues."""
        return (
            (ELLIPSIS + " " if self.continues_before else "")
            + self.text
            + (" " + ELLIPSIS if self.continues_after else "")
        )


def sentences_problem(sentences: list[str], numbers: list[int], max_count: int = 3) -> str | None:
    """Why these sentence numbers cannot make a quote, or None if they can."""
    if not numbers:
        return "no sentences chosen"
    if len(numbers) > max_count:
        return f"more than {max_count} sentences"
    if any(not isinstance(n, int) or isinstance(n, bool) for n in numbers):
        return "sentence numbers must be whole numbers"
    if any(n < 1 or n > len(sentences) for n in numbers):
        return "a sentence number does not exist"
    if numbers != list(range(numbers[0], numbers[0] + len(numbers))):
        return "sentences are not consecutive"
    return None


def slice_quote(sentences: list[str], numbers: list[int]) -> Quote:
    """Copy consecutive sentences (numbered from 1) out of a stored passage."""
    problem = sentences_problem(sentences, numbers, max_count=len(sentences) or 1)
    if problem:
        raise ValueError(problem)
    first, last = numbers[0], numbers[-1]
    text = "".join(sentences[first - 1:last]).strip()
    return Quote(
        text=text,
        continues_before=first > 1,
        continues_after=last < len(sentences),
    )

"""The things Qasim or the coordinator has marked as not to be shown.

``data/hidden.txt`` holds one id per line; blank lines and everything after
a "#" are ignored. It is read the way ``data/approved.txt`` is
(``app/approvals.py``), once, when the app starts. The two lists work in
opposite directions: a quote that needs approval stays hidden until its id
is in the approved list, while a quiz question or an in-depth summary is
shown until its id is in this one.

Three kinds of id can stand here, and ``python scripts/check_bundles.py
--parts`` prints all of them:

- a quiz question: ``quiz-<surah>-<ayah>-<8 hex>``;
- one paragraph of a night's in-depth summary: ``para-<surah>-<ayah>-<8 hex>``
  (the first verse of the paragraph's section, then a short hash of the
  section's verses and the paragraph's English words:
  ``app.pipeline.checks.paragraph_id``);
- a night's whole in-depth summary: ``detail-<surah>-<ayah>-<surah>-<ayah>``,
  the first and the last verse of the range it was written for
  (``detail_id``).

An id is the same in the English and the Urdu primer, so one line hides the
thing in both.

The rule for a quiz (``shown_questions``)
-----------------------------------------
1. A question whose id is listed never reaches a page: not the quiz sheet,
   not the count on the last card, not the quiz's own key.
2. When the list takes a question out of a night's quiz and fewer than
   three are left (``QUIZ_LEAST``), the quiz is not offered at all that
   night. Three is the least the pipeline itself will keep
   (``checks.QUIZ_QUESTIONS``): a night with fewer than three sound
   questions has no quiz.
3. A quiz that none of the listed ids touches is left exactly as it is.

The rule for an in-depth summary (``shown_detail``)
---------------------------------------------------
Until 11 Dec 2026 a summary could only be hidden whole, and one wrong
sentence cost a night its summary. Now a reader who finds a wrong sentence
hides the paragraph it stands in:

1. A paragraph whose id is listed is not shown, in either language. Its id
   is built from its English words, so the line hides exactly the words that
   were read: a paragraph that is written again has another id and is shown
   until somebody reads it and lists it.
2. A section left with no paragraph is not shown, heading and all. The page
   numbers its parts from what is shown ("Part 2 of 5"), and each part still
   says which verses it covers, so a reader can see that a stretch of the
   night is not told.
3. When too little is left the summary is not offered at all: fewer than
   three sections (``DETAIL_LEAST_SECTIONS``, the fewest a summary is ever
   written with), or fewer than two thirds of its paragraphs
   (``DETAIL_LEAST_SHARE``). What is left then is a few remarks, not "what
   was recited tonight".
4. A ``detail-...`` line still hides the whole summary of that range, in
   either language. That id names the range and not the wording, so a
   summary written again for the same range stays hidden until the line is
   taken out: someone reads the new one first.
5. A summary that no listed id touches is left exactly as it is.

A hidden paragraph may leave the next one starting in mid-thought ("They
are told ..."). Code does not judge that here (it could not in Urdu):
whoever hides a paragraph reads the one after it, and hides that too when
it leans on the hidden one.

Nothing is changed in a stored primer or in a bundle: the list only decides
what is shown. Taking a line out of the file shows the thing again the next
time the app starts.
"""

from __future__ import annotations

from functools import lru_cache

from .config import DATA_DIR

HIDDEN_FILE = DATA_DIR / "hidden.txt"

#: The fewest questions a quiz may be left with by this list and still be offered.
QUIZ_LEAST = 3


@lru_cache(maxsize=1)
def hidden_ids() -> frozenset[str]:
    if not HIDDEN_FILE.exists():
        return frozenset()
    lines = HIDDEN_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(
        line.split("#", 1)[0].strip() for line in lines if line.split("#", 1)[0].strip()
    )


def is_hidden(item_id: str | None) -> bool:
    return bool(item_id) and item_id in hidden_ids()


def reset_hidden() -> None:
    hidden_ids.cache_clear()


def shown_questions(questions: list[dict] | None) -> list[dict] | None:
    """A quiz's questions (each a dict with an ``"id"``) as the hide list leaves them.

    The same list when none of them is hidden. Otherwise the ones that are
    not hidden, in their order, or None when fewer than ``QUIZ_LEAST`` are
    left: then the quiz is not offered.
    """
    if not questions:
        return questions
    left = [question for question in questions if not is_hidden(question.get("id"))]
    if len(left) == len(questions):
        return questions
    return left if len(left) >= QUIZ_LEAST else None


def detail_id(from_key: str, to_key: str) -> str:
    """The id of the in-depth summary written for a range: ``detail-6-111-7-87`` for 6:111 to 7:87."""
    return "detail-" + "-".join(str(key).strip().replace(":", "-") for key in (from_key, to_key))


#: The fewest sections an in-depth summary may be left with by this list and still be offered.
DETAIL_LEAST_SECTIONS = 3
#: The least share of its paragraphs that must be left: two thirds.
DETAIL_LEAST_SHARE = (2, 3)


def shown_detail(sections: list[dict] | None, from_key: str, to_key: str) -> list[dict] | None:
    """A range's in-depth summary as the hide list leaves it.

    ``sections`` are dicts with ``"paragraphs"`` and, beside them,
    ``"paragraph_ids"`` (one id for each paragraph; a section without
    them cannot lose a paragraph). Returned: the same list when no listed
    id touches it; None when the range's own ``detail-...`` id is listed;
    otherwise the sections with the listed paragraphs taken out, a
    section left empty taken out with them, or None when too little is
    left (``DETAIL_LEAST_SECTIONS``, ``DETAIL_LEAST_SHARE``).
    """
    if not sections:
        return sections
    if is_hidden(detail_id(from_key, to_key)):
        return None
    listed = hidden_ids()
    left: list[dict] = []
    total = kept_count = 0
    touched = False
    for section in sections:
        paragraphs = tuple(section.get("paragraphs") or ())
        ids = tuple(section.get("paragraph_ids") or ())
        total += len(paragraphs)
        if len(ids) != len(paragraphs) or not any(own_id in listed for own_id in ids):
            left.append(section)
            kept_count += len(paragraphs)
            continue
        touched = True
        kept = [(paragraph, own_id) for paragraph, own_id in zip(paragraphs, ids) if own_id not in listed]
        kept_count += len(kept)
        if kept:
            left.append(
                {
                    **section,
                    "paragraphs": tuple(paragraph for paragraph, _ in kept),
                    "paragraph_ids": tuple(own_id for _, own_id in kept),
                }
            )
    if not touched:
        return sections
    least, of = DETAIL_LEAST_SHARE
    if len(left) < DETAIL_LEAST_SECTIONS or kept_count * of < total * least:
        return None
    return left


def hidden_paragraphs(sections: list[dict] | None) -> list[str]:
    """The ids of a summary's paragraphs that the hide list names, in reading order."""
    listed = hidden_ids()
    return [
        own_id
        for section in sections or []
        for own_id in section.get("paragraph_ids") or ()
        if own_id in listed
    ]

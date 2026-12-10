"""The things Qasim or the coordinator has marked as not to be shown.

``data/hidden.txt`` holds one id per line; blank lines and everything after
a "#" are ignored. It is read the way ``data/approved.txt`` is
(``app/approvals.py``), once, when the app starts. The two lists work in
opposite directions: a quote that needs approval stays hidden until its id
is in the approved list, while a quiz question or an in-depth summary is
shown until its id is in this one.

Two kinds of id can stand here, and ``python scripts/check_bundles.py
--parts`` prints both:

- a quiz question: ``quiz-<surah>-<ayah>-<8 hex>``;
- a night's in-depth summary: ``detail-<surah>-<ayah>-<surah>-<ayah>``, the
  first and the last verse of the range it was written for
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
A summary is shown whole or not at all (half of one would read as the whole
night), so it is hidden whole: when the id of a range is listed, a night on
that range has no in-depth summary, in either language. The id names the
range and not the wording, so a summary written again for the same range
stays hidden until the line is taken out: someone reads the new one first.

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


def shown_detail(sections: list[dict] | None, from_key: str, to_key: str) -> list[dict] | None:
    """A range's in-depth summary as the hide list leaves it: the same sections, or None when it is listed."""
    if not sections:
        return sections
    return None if is_hidden(detail_id(from_key, to_key)) else sections

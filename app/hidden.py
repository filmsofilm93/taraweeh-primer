"""The things Qasim or the coordinator has marked as not to be shown.

``data/hidden.txt`` holds one id per line; blank lines and everything after
a "#" are ignored. It is read the way ``data/approved.txt`` is
(``app/approvals.py``), once, when the app starts. The two lists work in
opposite directions: a quote that needs approval stays hidden until its id
is in the approved list, while a quiz question is shown until its id is in
this one.

Today the ids here are quiz questions (``quiz-<surah>-<ayah>-<8 hex>``, as
``python scripts/check_bundles.py --parts`` prints them). A question's id is
the same in the English and the Urdu primer, so one line hides it in both.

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

Nothing is changed in a stored primer or in a bundle: the list only decides
what is shown. Taking a line out of the file shows the question again the
next time the app starts.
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

"""Rules the shared styles and the quiz's script must keep, read from the files themselves.

An independent review changed the app one line at a time and found changes no
test noticed. Each test here is for one of them: the calm rule for readers who
asked for less motion, the sky kept off paper, and the two things the quiz's
script must do with the number of the right answer.

There is no browser here and no JavaScript runner: these tests read the files
as text, and the page as the server sends it. The quiz played to its end in a
real browser is a check done by hand.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import helpers_reader as h
from helpers_lead import make_mosque as make_lead_mosque
from helpers_lead import sign_in

APP = Path(__file__).resolve().parent.parent / "app"
CSS = APP / "static" / "css"
TEMPLATES = APP / "templates"


def styles(name: str) -> str:
    """A stylesheet without its comments."""
    return re.sub(r"/\*.*?\*/", "", (CSS / name).read_text(encoding="utf-8"), flags=re.DOTALL)


def media_blocks(css: str, query: str) -> list[str]:
    """What stands inside every ``@media <query> { ... }`` of a stylesheet, braces matched."""
    blocks = []
    opener = re.compile(r"@media\s*" + re.escape(query) + r"\s*\{")
    for found in opener.finditer(css):
        depth, at = 1, found.end()
        while depth and at < len(css):
            depth += {"{": 1, "}": -1}.get(css[at], 0)
            at += 1
        assert depth == 0, f"an @media {query} block is never closed"
        blocks.append(css[found.end() : at - 1])
    return blocks


def rules(block: str) -> list[tuple[set[str], dict[str, str]]]:
    """The plain rules of a block: (the selectors, {property: value})."""
    found = []
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", block):
        declared = dict(
            (name.strip(), value.strip())
            for name, _, value in (line.partition(":") for line in body.split(";"))
            if name.strip()
        )
        found.append(({s.strip() for s in selectors.split(",")}, declared))
    return found


# -- nothing moves for a reader who asked for less ---------------------------------


def test_the_shared_styles_stop_every_movement_for_a_reader_who_asked_for_less():
    """The one rule every page relies on. The newer stylesheets only add movement for
    readers who have not asked for less; this is the rule that takes the rest away."""
    blocks = media_blocks(styles("tokens.css"), "(prefers-reduced-motion: reduce)")
    assert len(blocks) == 1
    ((selectors, declared),) = rules(blocks[0])
    # Every element, and the two things an element can draw beside itself.
    assert selectors == {"*", "*::before", "*::after"}
    assert declared["animation"] == "none !important"
    assert declared["transition"] == "none !important"
    assert declared["scroll-behavior"] == "auto !important"


def test_no_stylesheet_overrules_the_calm_rule():
    """The calm rule wins by ``!important`` alone. A movement declared ``!important``
    anywhere else would beat it, so there is none."""
    sheets = sorted(path.name for path in CSS.glob("*.css"))
    assert {"tokens.css", "reader.css", "extras.css", "lead.css", "print.css", "prep.css"} <= set(sheets)
    for name in sheets:
        css = styles(name)
        if name == "tokens.css":
            (calm,) = media_blocks(css, "(prefers-reduced-motion: reduce)")
            css = css.replace(calm, "")
        for declared, value in re.findall(r"\b((?:animation|transition)[a-z-]*)\s*:([^;}]*!important)", css):
            # Pausing is not moving: the rule that stills a hidden tab may insist.
            assert declared == "animation-play-state" and "paused" in value, (name, declared, value)
        assert not re.search(r"scroll-behavior\s*:[^;}]*!important", css), name


def page_templates() -> list[Path]:
    """Every template that is a whole page (not a piece another template pulls in)."""
    return [
        path
        for path in sorted(TEMPLATES.rglob("*.html"))
        if not path.name.startswith("_") and path.parent.name != "cards" and path.name != "base.html"
    ]


def test_every_page_is_built_on_the_frame_that_loads_the_shared_styles():
    base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
    assert "<link rel=\"stylesheet\" href=\"{{ url_for('static', filename='css/tokens.css') }}\">" in base
    pages = page_templates()
    assert len(pages) >= 14
    for page in pages:
        seen, at = [], page
        while at.name != "base.html":
            parent = re.search(r'{%-?\s*extends\s+"([^"]+)"', at.read_text(encoding="utf-8"))
            assert parent, f"{page.relative_to(TEMPLATES)} is not built on base.html"
            at = TEMPLATES / parent.group(1)
            assert at not in seen
            seen.append(at)
        # No page starts a document of its own beside the frame.
        assert "<html" not in page.read_text(encoding="utf-8"), page.name


def test_every_picture_and_font_a_stylesheet_names_is_shipped_with_the_app():
    """Each ``url(...)`` is a file of the app's own (the art in img/art/ among them), never another site's."""
    named = 0
    for path in sorted(CSS.glob("*.css")):
        for url in re.findall(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", styles(path.name)):
            if url.startswith("#"):
                continue  # a gradient or filter inside the page itself
            assert url.startswith("../"), (path.name, url)
            assert (CSS / url).resolve().is_file(), (path.name, url)
            named += 1
    assert named >= 3


# -- the sky stays off paper ---------------------------------------------------------


def test_the_sky_is_never_printed():
    """The sky is a dark layer fixed behind the page. Printed, it would cover a sheet in ink."""
    print_rules = [rule for block in media_blocks(styles("tokens.css"), "print") for rule in rules(block)]
    hidden = [declared for selectors, declared in print_rules if ".sky" in selectors]
    assert hidden == [{"display": "none"}]
    # No other stylesheet shows it again on paper.
    for path in sorted(CSS.glob("*.css")):
        for block in media_blocks(styles(path.name), "print"):
            for selectors, declared in rules(block):
                if any(re.fullmatch(r"(?:[\w.#-]+\s+)*\.sky", s) for s in selectors) and path.name != "tokens.css":
                    assert "display" not in declared, path.name

    # One element holds the whole sky, so hiding it hides every star in it.
    moon = (TEMPLATES / "reader" / "_moon.html").read_text(encoding="utf-8")
    macro = moon.split("{% macro night_sky() -%}", 1)[1].split("{%- endmacro %}", 1)[0].strip()
    assert macro.startswith('<div class="sky" aria-hidden="true">') and macro.endswith("</div>")
    assert macro.count("<div") == macro.count("</div>") == 3
    assert macro.count("sky-tw") == 8 and "sky-side" in macro


def test_the_printed_pages_either_have_no_sky_or_hide_it(client, session):
    make_lead_mosque(session, night=3)
    sign_in(client, "test-masjid")
    # The door poster is drawn under the sky on screen: the shared styles take it off the paper.
    poster = client.get("/m/test-masjid/poster").get_data(as_text=True)
    assert '<div class="sky" aria-hidden="true">' in poster and "css/tokens.css" in poster
    # The large-print sheet and the imam's prep sheet never hold it at all.
    for path in ("/m/test-masjid/tonight/print", "/m/test-masjid/prep"):
        page = client.get(path)
        assert page.status_code == 200
        assert 'class="sky"' not in page.get_data(as_text=True), path


# -- the quiz's script and the number of the right answer -------------------------------


def quiz_script() -> str:
    """``quiz.js`` without comments, on single spaces, so a test can look for a statement."""
    script = (APP / "static" / "js" / "quiz.js").read_text(encoding="utf-8")
    code = re.sub(r"/\*.*?\*/", "", script, flags=re.DOTALL)
    code = "\n".join(line.split("//")[0] for line in code.splitlines())
    return " ".join(code.split())


def quiz_sheet(client, session, language: str) -> str:
    """The quiz sheet of a night that has one, as the server sends it."""
    h.make_mosque(session)
    h.seed_night_one(session, extras=True)
    page = client.get(f"/m/test/tonight?lang={language}").get_data(as_text=True)
    return page.split('id="sheet-quiz"')[1].split("</section>")[0]


def quiz_items(sheet: str) -> list[tuple[str, str]]:
    """Each question of the sheet as (its block's own tag, what the block holds)."""
    items = []
    for part in sheet.split('<div class="quiz-item"')[1:]:
        opener, body = part.split(">", 1)
        items.append((opener, body.split('<div class="quiz-result"', 1)[0]))
    assert len(items) == 3
    return items


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_page_names_the_right_answer_in_one_place_that_the_script_takes_away(client, session, language):
    """Before a reader chooses, nothing in the page may tell the right option from the others.

    The page as the server sends it holds the answer's number once for each
    question, as ``data-answer`` on the question's own block, and its words
    inside the fold-out. The script takes both out of the page before it
    shows a question.
    """
    right = {1: 2, 2: 3, 3: 1}  # the test primer's answers
    for number, (opener, body) in enumerate(quiz_items(quiz_sheet(client, session, language)), start=1):
        assert re.findall(r'data-answer="(\d)"', opener) == [str(right[number])]
        assert "data-answer" not in body
        asked, fold = body.split("<details", 1)
        # The three options are marked up alike: only their own number and words differ.
        options = re.findall(r"<li([^>]*)>(.*?)</li>", asked, flags=re.S)
        assert [attrs for attrs, _ in options] == [f' class="quiz-choice" data-quiz-option="{i}"' for i in (1, 2, 3)]
        assert all(re.fullmatch(r'<span class="quiz-option-text">[^<]+</span>', inner) for _, inner in options)
        # Nothing else in the question says which is right.
        assert not re.search(r"right|correct|answer", re.sub(r'class="quiz-[a-z-]*"', "", asked))
        # The fold-out holds the answer in words: the words of the option that number points at.
        said = re.search(r'<strong class="quiz-right-text">([^<]+)</strong>', fold).group(1)
        assert said == re.search(r">([^<]+)<", options[right[number] - 1][1]).group(1)

    code = quiz_script()
    # The script reads the number from that one place...
    read = "answer: parseInt(item.getAttribute('data-answer'), 10),"  # the number itself, nothing done to it
    took = "item.removeAttribute('data-answer');"
    assert code.count(read) == 1 and code.count(took) == 1
    # ...and takes it out of the page while it sets the question up, before any question is shown.
    setup = code.split("var questions = all('[data-quiz-item]', quiz).map(function (item, index) {", 1)[1]
    setup = setup.split("return q; });", 1)[0]
    assert read in setup and took in setup and setup.index(read) < setup.index(took)
    assert code.index(took) < code.index("function show(")
    # It never writes the number back anywhere in the page.
    assert code.count("data-answer") == 2
    for writer in ("setAttribute('data-answer", 'setAttribute("data-answer', "dataset.answer", "dataset['answer"):
        assert writer not in code, writer
    # The answer's words leave the page with it: the fold-out and its three parts.
    assert "var fold = item.querySelector('details.quiz-answer');" in setup
    assert "[q.right, q.explain, q.after].forEach(function (part) { if (part && part.parentNode) part.parentNode.removeChild(part); });" in setup
    assert "if (fold) item.removeChild(fold);" in setup


def test_the_script_marks_the_right_option_by_the_pages_own_number():
    """After a choice, "right" is the option whose number the page gave, and nothing else."""
    code = quiz_script()
    # An option's number is the page's own, counted from 1 in the stored order.
    assert "var number = parseInt(choice.getAttribute('data-quiz-option'), 10);" in code
    assert "button.addEventListener('click', function () { choose(index, number); });" in code
    draw = code.split("function draw(index) {", 1)[1].split("function show(", 1)[0]
    assert "var q = questions[index]; var value = chosen[index];" in draw
    assert "var number = i + 1;" in draw
    # The classes and the mark of each option: chosen is the reader's, right is the page's.
    assert "button.classList.toggle('is-chosen', !!value && number === value);" in draw
    assert "button.classList.toggle('is-right', !!value && number === q.answer);" in draw
    assert (
        "var kind = number === q.answer ? (number === value ? 'chosen-right' : 'right') "
        ": (number === value ? 'chosen' : '');"
    ) in draw
    # Nothing is marked before the reader has chosen.
    unlocked = "if (!value) { button.removeAttribute('aria-disabled'); return; }"
    assert unlocked in draw and draw.index(unlocked) < draw.index("var kind =")
    # The verdict, the answer in words (after a miss only) and the count at the end use the same number.
    assert "quiz.getAttribute(value === q.answer ? 'data-right' : 'data-wrong')" in draw
    assert "if (value !== q.answer && q.right) q.said.appendChild(q.right);" in draw
    assert "var right = value === questions[index].answer;" in code
    # The number is the page's from start to end: once read, it is never set again.
    assert not re.search(r"\.answer\s*=(?!=)", code)
    # One choice a question: a second tap changes nothing.
    assert "if (index !== at || chosen[index]) return;" in code


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_page_holds_the_three_marks_the_script_asks_for(client, session, language):
    sheet = quiz_sheet(client, session, language)
    assert re.findall(r'<template data-quiz-mark="([a-z-]+)">', sheet) == ["chosen-right", "right", "chosen"]
    code = quiz_script()
    for kind in ("chosen-right", "right", "chosen"):
        assert f"'{kind}'" in code

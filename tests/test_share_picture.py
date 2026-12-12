"""The share picture: one night as a 1080 by 1350 PNG to send on WhatsApp.

Qasim, 12 Dec 2026: "Verse name, not its text". The picture names the verses
and carries tonight's line; no verse's own text ever reaches the drawing.
Every verse, translation and model string here is a placeholder in square
brackets, or the neutral non-religious Arabic of ``helpers_reader``.
"""

from __future__ import annotations

import html as html_lib
import io
from datetime import date, timedelta

import pytest
from PIL import Image, ImageDraw

import helpers_reader as h
from app import db, hidden, schedule
from app import share_picture as sp
from app.i18n import t
from app.models import Primer
from app.nights import compute_nights

NIGHTS = compute_nights("juz")
#: A sentence for the summary's first and second place; the first ends where the second begins.
FIRST = "[the first placeholder sentence of tonight]."
SECOND = "[the second placeholder sentence]."


@pytest.fixture(autouse=True)
def _simple_find(monkeypatch):
    h.use_simple_find(monkeypatch)


@pytest.fixture(autouse=True)
def _empty_cache():
    sp._cache.clear()
    yield
    sp._cache.clear()


@pytest.fixture()
def drawn(monkeypatch):
    """Every string handed to Pillow's text drawing, in order."""
    seen: list[str] = []
    real = ImageDraw.ImageDraw.text

    def spy(self, xy, text, *args, **kwargs):
        seen.append(text)
        return real(self, xy, text, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    return seen


def content(language: str = "en", summary: str | None = None) -> dict:
    body = h.full_content(language)
    body["summary"] = summary if summary is not None else f"{FIRST} {SECOND}\n\n[{language} paragraph two]."
    return body


def real_mosque(session, slug: str = "real", days_ago: int = 3):
    """A real (not demo) mosque, ``days_ago`` days into its plan, with tonight's primer in English."""
    mosque = h.make_mosque(session, slug, fixed_night=None, first_night=date.today() - timedelta(days=days_ago))
    now = schedule.get_schedule(db.session, mosque)
    db.session.commit()
    return mosque, now.tonight


def primer_for(session, number: int, language: str = "en", **kw) -> None:
    night = NIGHTS[number - 1]
    h.add_primer(session, content(language, **kw), language=language, span=(night.from_key, night.to_key))


def picture(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


# -- which nights answer ---------------------------------------------------------


def test_tonight_and_past_nights_answer_with_a_1080_by_1350_png(client, session):
    h.add_chapters(session)
    _, tonight = real_mosque(session)
    for number in range(1, tonight + 1):
        primer_for(session, number)
    for number in range(1, tonight + 1):
        answer = client.get(f"/m/real/night/{number}/picture.png?lang=en")
        assert answer.status_code == 200, number
        assert answer.mimetype == "image/png"
        image = picture(answer.data)
        assert image.format == "PNG" and image.size == (sp.WIDTH, sp.HEIGHT) == (1080, 1350)
        assert "max-age" in answer.headers["Cache-Control"] and answer.headers["ETag"]
    again = client.get(f"/m/real/night/{tonight}/picture.png?lang=en", headers={"If-None-Match": answer.headers["ETag"]})
    assert again.status_code == 304


def test_a_night_not_open_yet_has_no_picture_at_a_real_mosque(client, session):
    _, tonight = real_mosque(session)
    for number in (tonight + 1, tonight + 2, len(NIGHTS)):
        primer_for(session, number)  # written ahead: still not to be read ahead
        refused = client.get(f"/m/real/night/{number}/picture.png?lang=en")
        assert refused.status_code == 404, number
        assert refused.mimetype != "image/png"


def test_the_demo_opens_any_night_that_is_ready(client, session):
    h.make_mosque(session, "demo", fixed_night=8)
    for number in (1, 8, 9, len(NIGHTS)):
        primer_for(session, number)
        assert client.get(f"/m/demo/night/{number}/picture.png?lang=en").status_code == 200, number


def test_the_card_address_carries_the_language_in_its_path(client, session):
    real_mosque(session)
    primer_for(session, 1)
    by_path = client.get("/m/real/night/1/picture/en.png")
    by_query = client.get("/m/real/night/1/picture.png?lang=en")
    assert by_path.status_code == by_query.status_code == 200
    assert by_path.data == by_query.data
    assert client.get("/m/real/night/1/picture/ar.png").status_code == 404  # no Arabic primer
    assert client.get("/m/real/night/1/picture/fr.png").status_code == 404
    plain = client.get("/m/real/night/1/picture.png", headers={"Accept-Language": "en"})
    assert plain.status_code == 200 and "Accept-Language" in plain.headers["Vary"]


def test_unknown_mosques_and_nights_are_not_found(client, session):
    real_mosque(session)
    for path in (
        "/m/nobody/night/1/picture.png",
        "/m/real/night/0/picture.png",
        f"/m/real/night/{len(NIGHTS) + 1}/picture.png",
        "/m/real/night/x/picture.png",
    ):
        assert client.get(path).status_code == 404, path


def test_a_night_whose_primer_is_not_ready_has_no_picture(client, session):
    _, tonight = real_mosque(session)
    night = NIGHTS[tonight - 1]
    h.add_primer(session, None, status=Primer.GENERATING, span=(night.from_key, night.to_key))
    assert client.get(f"/m/real/night/{tonight}/picture.png?lang=en").status_code == 404
    primer_for(session, 1)  # English only: no Arabic or Urdu picture yet
    assert client.get("/m/real/night/1/picture.png?lang=en").status_code == 200
    for language in ("ar", "ur"):
        assert client.get(f"/m/real/night/1/picture.png?lang={language}").status_code == 404
    assert client.get("/m/real/night/2/picture.png?lang=en").status_code == 404  # nothing written


def test_the_picture_never_starts_a_writing(client, session, monkeypatch):
    from app import generation

    def refuse(*args, **kwargs):
        raise AssertionError("a reader's picture asked for a writing")

    for name in ("enqueue", "queue_primer", "queue_night", "run_job"):
        if hasattr(generation, name):
            monkeypatch.setattr(generation, name, refuse)
    real_mosque(session)
    primer_for(session, 1)
    assert client.get("/m/real/night/1/picture.png?lang=en").status_code == 200


# -- what is drawn -----------------------------------------------------------------


def test_no_verse_text_ever_reaches_the_drawing(client, session, drawn):
    """The verses of night 1 are stored (placeholders), with their translations: none is drawn."""
    h.make_mosque(session)  # the demo-like test mosque, on night 1
    h.seed_night_one(session, languages=("en",))
    keys = sorted({*h.LISTEN_KEYS, "1:6", "2:127", "2:128"})
    assert client.get("/m/test/night/1/picture.png?lang=en").status_code == 200
    text = " ".join(drawn)
    for key in keys:
        assert f"[w1-{key}]" not in text and f"[simple {key}]" not in text
        assert f"translation of {key}" not in text
    assert "[w" not in text and "[simple" not in text
    # What is drawn instead: the night, the verse keys of its two ends, and tonight's line.
    assert "Night 1" in drawn and "Test Masjid" in drawn
    assert any("1:1" in s and "2:141" in s for s in drawn)
    assert "[en summary paragraph one]" in text
    assert t("en", "share_picture_ai") in drawn


def test_tonights_line_is_the_first_sentence_the_page_shows(client, session, drawn):
    real_mosque(session)
    primer_for(session, 1)
    assert client.get("/m/real/night/1/picture.png?lang=en").status_code == 200
    text = " ".join(drawn)
    assert "[the first placeholder sentence of tonight]" in text
    assert SECOND not in text and "paragraph two" not in text


def test_a_hidden_summary_sentence_is_never_used(client, session, drawn, monkeypatch):
    real_mosque(session)
    primer_for(session, 1)
    night = NIGHTS[0]
    listed = frozenset({hidden.brief_id(night.from_key, night.to_key, FIRST)})
    monkeypatch.setattr(hidden, "hidden_ids", lambda: listed)
    assert client.get("/m/real/night/1/picture.png?lang=en").status_code == 200
    text = " ".join(drawn)
    assert "first placeholder sentence" not in text
    assert "[the second placeholder sentence]" in text  # the page's first shown sentence


def test_no_shown_summary_sentence_means_no_line_and_no_ai_note(client, session, drawn):
    real_mosque(session)
    primer_for(session, 1, summary="")
    assert client.get("/m/real/night/1/picture.png?lang=en").status_code == 200
    assert t("en", "share_picture_ai") not in drawn
    assert sp.tonights_line(()) == "" and sp.tonights_line(("",)) == ""


@pytest.mark.parametrize("language", ["en", "ar", "ur"])
def test_every_language_draws(client, session, drawn, language):
    h.add_chapters(session)
    real_mosque(session)
    summary = h.NEUTRAL_ARABIC if language != "en" else None
    primer_for(session, 1, language, summary=summary)
    answer = client.get(f"/m/real/night/1/picture.png?lang={language}")
    assert answer.status_code == 200
    assert picture(answer.data).size == (1080, 1350)
    text = " ".join(drawn)
    if sp.has_raqm():
        assert any(sp.needs_shaping(s) for s in drawn) == (language != "en")
    if language != "en":
        assert "هذا كتاب جديد" in text  # the line's first words, shaped as one run
        assert "البيت الكبير." not in text  # the second sentence is not the line


def test_each_language_is_its_own_picture(client, session):
    real_mosque(session)
    for language in ("en", "ar", "ur"):
        primer_for(session, 1, language, summary=h.NEUTRAL_ARABIC if language != "en" else None)
    tags = {client.get(f"/m/real/night/1/picture.png?lang={lang}").headers["ETag"] for lang in ("en", "ar", "ur")}
    assert len(tags) == 3


def test_without_raqm_a_line_in_arabic_script_is_left_out_never_drawn_unshaped(client, session, drawn, monkeypatch):
    monkeypatch.setattr(sp, "has_raqm", lambda: False)
    h.add_chapters(session)
    real_mosque(session)
    primer_for(session, 1, "ar", summary=h.NEUTRAL_ARABIC)
    answer = client.get("/m/real/night/1/picture.png?lang=ar")
    assert answer.status_code == 200
    assert picture(answer.data).size == (1080, 1350)
    assert drawn, "the address and the mosque's name are still drawn"
    assert not any(sp.needs_shaping(s) for s in drawn)
    assert any("/m/real/tonight" in s for s in drawn)


def test_the_cache_draws_a_night_once(client, session, monkeypatch):
    real_mosque(session)
    primer_for(session, 1)
    calls = []
    real = sp.draw
    monkeypatch.setattr(sp, "draw", lambda p: calls.append(p) or real(p))
    first = client.get("/m/real/night/1/picture.png?lang=en")
    second = client.get("/m/real/night/1/picture.png?lang=en")
    assert first.data == second.data and len(calls) == 1


# -- the button on the Share card -------------------------------------------------------


def test_the_share_card_has_the_picture_button_and_a_link_without_scripts(client, session):
    _, tonight = real_mosque(session)
    primer_for(session, tonight)
    primer_for(session, 1)
    page = html_lib.unescape(client.get("/m/real/tonight?lang=en").get_data(as_text=True))
    src = f"/m/real/night/{tonight}/picture/en.png"
    assert f'href="{src}"' in page and f'data-src="{src}"' in page
    assert t("en", "share_picture_button") in page
    assert "data-share-picture-button hidden" in page  # the script shows the button
    assert 'role="status" aria-live="polite" data-share-picture-status' in page
    past = html_lib.unescape(client.get("/m/real/night/1?lang=en").get_data(as_text=True))
    assert t("en", "share_picture_button_past") in past
    assert "/m/real/night/1/picture/en.png" in past
    assert "picture.png?lang=" not in page + past  # a "?lang=" link on a page is a language switch


@pytest.mark.parametrize("language", ["ar", "ur"])
def test_the_button_speaks_the_pages_language(client, session, language):
    real_mosque(session)
    primer_for(session, 1, language, summary=h.NEUTRAL_ARABIC)
    page = html_lib.unescape(client.get(f"/m/real/night/1?lang={language}").get_data(as_text=True))
    assert t(language, "share_picture_button_past") in page
    assert f"/m/real/night/1/picture/{language}.png" in page

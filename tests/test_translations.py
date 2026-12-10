from app.approvals import approved_ids, is_approved, reset_approvals
from app.translations import plain_text, split_footnotes


def test_text_without_footnotes_is_unchanged():
    parsed = split_footnotes("[verse 2:255 in translation]")
    assert parsed.segments == ("[verse 2:255 in translation]",)
    assert parsed.footnotes == ()
    assert parsed.plain == "[verse 2:255 in translation]"


def test_inline_footnotes_are_split_out_in_order():
    text = "First part,[[Note one.]] second part.[[Note two.]]"
    parsed = split_footnotes(text)
    assert parsed.segments == ("First part,", " second part.", "")
    assert parsed.footnotes == ("Note one.", "Note two.")
    assert parsed.plain == "First part, second part."
    assert plain_text(text) == "First part, second part."


def test_segments_and_footnotes_rebuild_the_stored_text():
    text = "A[[one]] B [[two]]C"
    parsed = split_footnotes(text)
    rebuilt = parsed.segments[0]
    for note, segment in zip(parsed.footnotes, parsed.segments[1:]):
        rebuilt += "[[" + note + "]]" + segment
    assert rebuilt == text


def test_approved_ids_reads_the_file(tmp_path, monkeypatch):
    import app.approvals as approvals

    path = tmp_path / "approved.txt"
    path.write_text("# comment\n\nocc-abc\nword-def  # checked\n", encoding="utf-8")
    monkeypatch.setattr(approvals, "APPROVED_FILE", path)
    reset_approvals()
    try:
        assert approved_ids() == frozenset({"occ-abc", "word-def"})
        assert is_approved("occ-abc") and not is_approved("occ-zzz") and not is_approved(None)
    finally:
        reset_approvals()

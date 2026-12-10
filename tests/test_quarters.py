"""The quarters file is built from a published metadata file, never typed by hand."""

import json

from app.config import DATA_DIR
from app.quran_meta import get_meta


def _data():
    return json.loads((DATA_DIR / "quarters.json").read_text(encoding="utf-8"))


def test_240_quarters_strictly_increasing_from_1_1():
    meta = get_meta()
    quarters = _data()["quarters"]
    assert len(quarters) == 240
    assert quarters[0] == "1:1"
    positions = [meta.index(k) for k in quarters]
    assert positions == sorted(set(positions))


def test_114_surahs_and_6236_verses():
    counts = _data()["verse_counts"]
    assert len(counts) == 114
    assert sum(counts) == 6236
    assert get_meta().last_key == "114:6"

"""The tables.

Eight come straight from the build brief: mosque, override, night_snapshot,
verse, verse_translation, chapter, primer and passage. Two small ones keep the
app running: ``meta`` (names of the translation and reciter in use) and
``event_log`` (wrong-PIN attempts, generation runs, Qaf searches, model calls).

Stored primers hold verse keys and sentence numbers, never Arabic text. Pages
join to ``verse`` and ``passage`` for the text itself.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    inspect,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.schema import CreateColumn

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Mosque(Base):
    __tablename__ = "mosque"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    city: Mapped[str] = mapped_column(String(120), default="")
    timezone: Mapped[str] = mapped_column(String(64))  # IANA name, e.g. America/Edmonton
    pin_hash: Mapped[str] = mapped_column(String(255))
    preset: Mapped[str] = mapped_column(String(16))  # a key of nights.PRESETS
    first_night: Mapped[date] = mapped_column(Date)  # evening of the first taraweeh
    show_occasions: Mapped[bool] = mapped_column(Boolean, default=False)
    fixed_night: Mapped[int | None] = mapped_column(Integer, nullable=True)  # demo only
    range_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    overrides: Mapped[list["Override"]] = relationship(
        back_populates="mosque", cascade="all, delete-orphan"
    )
    snapshots: Mapped[list["NightSnapshot"]] = relationship(
        back_populates="mosque", cascade="all, delete-orphan"
    )

    @property
    def is_demo(self) -> bool:
        """A mosque with a fixed night is the demo: its edits preview but never save."""
        return self.fixed_night is not None


class Override(Base):
    """A night whose range the lead changed: its end ayah, and since 10 Dec 2026 its start too.

    ``start_key`` is empty (NULL) when the night starts as planned, one ayah
    after the night before. Every row written before the column existed is
    like that.
    """

    __tablename__ = "override"
    __table_args__ = (UniqueConstraint("mosque_id", "night", name="uq_override_mosque_night"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mosque_id: Mapped[int] = mapped_column(ForeignKey("mosque.id", ondelete="CASCADE"), index=True)
    night: Mapped[int] = mapped_column(Integer)
    end_key: Mapped[str] = mapped_column(String(8))
    start_key: Mapped[str | None] = mapped_column(String(8), nullable=True)

    mosque: Mapped[Mosque] = relationship(back_populates="overrides")


class NightSnapshot(Base):
    """A night's range, frozen once the night has been tonight."""

    __tablename__ = "night_snapshot"
    __table_args__ = (UniqueConstraint("mosque_id", "night", name="uq_snapshot_mosque_night"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mosque_id: Mapped[int] = mapped_column(ForeignKey("mosque.id", ondelete="CASCADE"), index=True)
    night: Mapped[int] = mapped_column(Integer)
    from_key: Mapped[str] = mapped_column(String(8))
    to_key: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    mosque: Mapped[Mosque] = relationship(back_populates="snapshots")


class Verse(Base):
    """A stored verse, exactly as its source (a QUL file or the Quran API) has it."""

    __tablename__ = "verse"

    verse_key: Mapped[str] = mapped_column(String(8), primary_key=True)  # "2:255"
    chapter: Mapped[int] = mapped_column(Integer, index=True)
    number: Mapped[int] = mapped_column(Integer)
    idx: Mapped[int] = mapped_column(Integer, unique=True)  # 1..6236, reading order
    text_uthmani: Mapped[str] = mapped_column(Text, default="")  # for display; "" until loaded
    text_simple: Mapped[str] = mapped_column(Text, default="")  # for Qaf searches
    # Word-by-word data, or None until loaded. A list of
    # {"position": 1, "text": "<Arabic word>", "char_type": "word" | "end",
    #  "translation": "<short English meaning>", "transliteration": "..."}.
    words: Mapped[list | None] = mapped_column(JSON, nullable=True)
    audio_url: Mapped[str | None] = mapped_column(String(500), nullable=True)  # absolute URL
    quarter: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1..240
    # The two scripts a reader can choose between (Qasim, 12 Dec 2026), from QUL
    # files and shown only: the pipeline, Recite and the word data keep
    # ``text_uthmani`` and ``words``. None until loaded.
    #: The Uthmani text as QUL's QPC Hafs file has it, the verse's number at its end
    #: (the KFGQPC Hafs font draws it as the end-of-verse ornament).
    text_hafs: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The IndoPak text: its words joined by spaces, without the verse's number.
    text_indopak: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The same IndoPak words in order (the first is word 1), to mark a word by position.
    indopak_words: Mapped[list | None] = mapped_column(JSON, nullable=True)

    @property
    def display_text(self) -> str:
        """The Arabic to show: the Uthmani script, or the simple script until that is loaded."""
        return self.text_uthmani or self.text_simple


class VerseTranslation(Base):
    """One verse in one named, published translation, exactly as its source has it.

    ``text`` may carry the translator's inline footnotes in double square
    brackets: see app/translations.py.
    """

    __tablename__ = "verse_translation"

    verse_key: Mapped[str] = mapped_column(String(8), primary_key=True)
    translation_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    text: Mapped[str] = mapped_column(Text)


class Chapter(Base):
    __tablename__ = "chapter"

    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    name_arabic: Mapped[str] = mapped_column(String(80))
    name_simple: Mapped[str] = mapped_column(String(80))  # transliterated
    meanings: Mapped[dict] = mapped_column(JSON, default=dict)  # {"en": "...", "ur": "..."}
    revelation_place: Mapped[str] = mapped_column(String(20), default="")  # makkah / madinah
    verses_count: Mapped[int] = mapped_column(Integer)


class Primer(Base):
    """A generated primer. It belongs to a range, not to a mosque."""

    __tablename__ = "primer"

    QUEUED = "queued"
    GENERATING = "generating"
    READY = "ready"
    FAILED = "failed"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # sha of (range, language, translation, author set, stage versions): see versions.primer_key
    primer_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    from_key: Mapped[str] = mapped_column(String(8))
    to_key: Mapped[str] = mapped_column(String(8))
    language: Mapped[str] = mapped_column(String(8))  # "en", "ur", "ar"
    translation_id: Mapped[int] = mapped_column(Integer)
    author_set: Mapped[str] = mapped_column(String(200), default="")
    stage_versions: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(16), default=QUEUED, index=True)
    content: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    model: Mapped[str] = mapped_column(String(80), default="")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    __table_args__ = (Index("ix_primer_range_lang", "from_key", "to_key", "language"),)


class Passage(Base):
    """A cached Qaf passage. ``text`` is exactly what Qaf returned."""

    __tablename__ = "passage"

    passage_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    # quotes.split_sentences(text); "".join(sentences) == text
    sentences: Mapped[list] = mapped_column(JSON, default=list)
    title_en: Mapped[str] = mapped_column(String(400), default="")  # ready citation line
    title_ar: Mapped[str] = mapped_column(String(400), default="")
    url: Mapped[str] = mapped_column(String(500), default="")  # the passage on Qaf
    turath_url: Mapped[str] = mapped_column(String(500), default="")  # the printed page
    book_id: Mapped[str] = mapped_column(String(64), default="")
    book_title: Mapped[str] = mapped_column(String(300), default="")
    book_title_ar: Mapped[str] = mapped_column(String(300), default="")
    author_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    author_name: Mapped[str] = mapped_column(String(300), default="")
    author_name_ar: Mapped[str] = mapped_column(String(300), default="")
    pages: Mapped[list] = mapped_column(JSON, default=list)  # [{"vol": "4", "page": 233}]
    footnotes: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # {"before": [{"id": ..., "text": ...}], "after": [...]}, up to 5 each side, reading order
    neighbours: Mapped[dict] = mapped_column(JSON, default=dict)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RecitalQuiz(Base):
    """Questions on verses a reader recited on the Recite page (``app/recite.py``).

    Written on request, once per range, language and version
    (``recital_key``), and kept: the same verses recited again are answered
    from here. ``content`` is ``{"questions": [...], "sources": [...],
    "language": "<the questions' language>"}``: keys, numbers, the model's
    own words and the citations of the Qaf passages the questions drew on.
    No Quran text and no book text.
    """

    __tablename__ = "recital_quiz"

    QUEUED = "queued"
    WRITING = "writing"
    READY = "ready"
    NONE = "none"  # every question failed its checks: nothing to show
    FAILED = "failed"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    recital_key: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    from_key: Mapped[str] = mapped_column(String(8))
    to_key: Mapped[str] = mapped_column(String(8))
    language: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(16), default=QUEUED)
    content: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    mosque_slug: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Meta(Base):
    """Small named facts the pages need, such as the translation and reciter names."""

    __tablename__ = "meta"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict | list | str | int | None] = mapped_column(JSON, nullable=True)


class EventLog(Base):
    """Counted events: wrong PINs, generation runs, Qaf searches, model calls."""

    __tablename__ = "event_log"

    PIN_FAIL = "pin_fail"  # scope "<slug>|<address>"
    GENERATION = "generation"  # scope "<slug>" or "script"
    QAF_SEARCH = "qaf_search"  # scope "week"
    LLM_CALL = "llm_call"  # scope "<stage>", data holds tokens

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(24), index=True)
    scope: Mapped[str] = mapped_column(String(160), default="", index=True)
    data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


# -- columns added after the first databases were made ------------------------------
#
# ``create_all()`` makes a table that is missing but never alters one that
# exists. A database made before a column was added (a developer's
# ``instance/primer.db``, a host's database) would then fail on every page
# that reads the table. So the few columns added since are put in here, each
# time the tables are created, when they are missing. Only columns that may
# be empty can be added this way.

ADDED_COLUMNS: tuple[tuple[str, str], ...] = (
    ("override", "start_key"),
    ("verse", "text_hafs"),
    ("verse", "text_indopak"),
    ("verse", "indopak_words"),
)


@event.listens_for(Base.metadata, "after_create")
def add_missing_columns(metadata, connection, **_) -> None:
    """Add each column of ``ADDED_COLUMNS`` that an older database lacks. Changes nothing else."""
    inspector = inspect(connection)
    for table_name, column_name in ADDED_COLUMNS:
        table = metadata.tables[table_name]
        column = table.c[column_name]
        if not column.nullable or not inspector.has_table(table_name):
            continue
        if column_name in {found["name"] for found in inspector.get_columns(table_name)}:
            continue
        preparer = connection.dialect.identifier_preparer
        definition = CreateColumn(column).compile(dialect=connection.dialect)
        connection.execute(
            text(f"ALTER TABLE {preparer.format_table(table)} ADD COLUMN {definition}")
        )

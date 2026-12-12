"""Start-up: every step really runs, a second start changes nothing, a failed step never stops the app.

These tests build the app the way ``main.py`` does (not under TESTING), on a
SQLite file in a temporary folder so that two starts can share one database.
They read the repository's own data files and never use the network; the
background worker is never started for real.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import pytest
from sqlalchemy import event, func, inspect, select, text
from sqlalchemy.exc import OperationalError

import app as app_module
from app import config, create_app, db, demo, generation, models, quran_store, schedule, security
from app.config import get_settings, reset_settings
from app.models import Meta, Mosque, Override, Primer, Verse, VerseTranslation
from app.pipeline import bundles
from app.quran_meta import get_meta

DEMO_PIN = "246813"  # made up for the tests


@pytest.fixture()
def settings_env(monkeypatch):
    """A clean set of settings for a start: no demo PIN, no secret, the worker switched off."""
    for name, value in {"DEMO_PIN": "", "SECRET_KEY": "", "START_WORKER": "0", "DATABASE_URL": ""}.items():
        monkeypatch.setenv(name, value)
    reset_settings()

    def change(**values: str) -> None:
        for name, value in values.items():
            monkeypatch.setenv(name, value)
        reset_settings()

    yield change
    db.session.remove()
    monkeypatch.undo()
    reset_settings()


@pytest.fixture()
def database(tmp_path):
    return f"sqlite:///{tmp_path / 'start.db'}"


@pytest.fixture()
def steps(monkeypatch):
    """Stand-ins for the slow steps that record the order they ran in."""
    ran: list[str] = []
    monkeypatch.setattr(quran_store, "load_local", lambda s: ran.append("quran"))
    monkeypatch.setattr(generation, "load_seeds", lambda s: ran.append("seeds"))
    monkeypatch.setattr(demo, "ensure_demo", lambda s: ran.append("demo"))
    monkeypatch.setattr(generation, "start_worker", lambda app: ran.append("worker"))
    return ran


def count(model) -> int:
    with db.session_scope() as s:
        return s.scalar(select(func.count()).select_from(model))


def stored_seed_keys() -> set[str]:
    """The primer keys of the files in data/primers/, as the files themselves give them."""
    keys = set()
    for path in bundles.PRIMERS_DIR.glob("*.json"):
        try:
            keys.add(json.loads(path.read_text(encoding="utf-8"))["primer"]["primer_key"])
        except (ValueError, KeyError, OSError):
            pass  # a file the loader skips as well
    return keys


# -- the real thing -----------------------------------------------------------------


def test_a_first_start_loads_the_quran_the_primers_and_the_demo(settings_env, database, caplog):
    settings_env(DEMO_PIN=DEMO_PIN)
    seeds = stored_seed_keys()
    with caplog.at_level(logging.INFO):
        app = create_app({"DATABASE_URL": database})
    assert "start-up step failed" not in caplog.text

    # The whole Quran, in the script and in both translations.
    total = get_meta().total_verses
    assert count(Verse) == total
    assert count(VerseTranslation) == 2 * total
    # Every pre-generated primer in data/primers/ is stored and ready.
    with db.session_scope() as s:
        ready = set(s.scalars(select(Primer.primer_key).where(Primer.status == Primer.READY)))
    assert seeds <= ready
    # The demo mosque, signed in to with the PIN from the setting.
    with db.session_scope() as s:
        mosque = s.scalar(select(Mosque).where(Mosque.slug == "demo"))
        assert mosque is not None and mosque.fixed_night == 8
        assert security.check_pin(mosque.pin_hash, DEMO_PIN)
    assert DEMO_PIN not in caplog.text

    client = app.test_client()
    assert client.get("/healthz").get_json() == {"ok": True, "database": "sqlite"}
    assert 'href="/m/demo/tonight"' in client.get("/").get_data(as_text=True)
    assert client.get("/m/demo/tonight").status_code == 200
    assert client.get("/m/demo/prep").status_code == 303  # behind the PIN


def test_a_second_start_changes_nothing(settings_env, database, caplog):
    settings_env(DEMO_PIN=DEMO_PIN)
    create_app({"DATABASE_URL": database})
    with db.session_scope() as s:
        before = (
            s.scalar(select(func.count()).select_from(Verse)),
            s.scalar(select(func.count()).select_from(VerseTranslation)),
            s.scalar(select(func.count()).select_from(Primer)),
            s.scalar(select(func.count()).select_from(Mosque)),
            s.scalar(select(Mosque.pin_hash).where(Mosque.slug == "demo")),
            {m.key: m.value for m in s.scalars(select(Meta))},
        )
    with caplog.at_level(logging.INFO):
        create_app({"DATABASE_URL": database})
    with db.session_scope() as s:
        after = (
            s.scalar(select(func.count()).select_from(Verse)),
            s.scalar(select(func.count()).select_from(VerseTranslation)),
            s.scalar(select(func.count()).select_from(Primer)),
            s.scalar(select(func.count()).select_from(Mosque)),
            s.scalar(select(Mosque.pin_hash).where(Mosque.slug == "demo")),
            {m.key: m.value for m in s.scalars(select(Meta))},
        )
    assert after == before
    assert "imported" not in caplog.text and "the demo mosque was created" not in caplog.text
    assert "start-up step failed" not in caplog.text


# -- the wiring -----------------------------------------------------------------------


def test_the_steps_run_in_order_each_with_a_session(settings_env, database, steps):
    create_app({"DATABASE_URL": database})
    assert steps == ["quran", "seeds", "demo"]  # START_WORKER=0: no worker


def test_no_step_is_a_stub_any_more():
    # The steps are the real functions of their modules, called directly.
    assert not hasattr(app_module, "_when_built")
    for step in (quran_store.load_local, generation.load_seeds, demo.ensure_demo, generation.start_worker):
        assert callable(step)


@pytest.mark.parametrize("broken", ["quran", "seeds", "demo"])
def test_a_step_that_fails_is_logged_and_the_app_still_starts(
    settings_env, database, steps, monkeypatch, caplog, broken
):
    def fail(session):
        steps.append(f"{broken} failed")
        raise RuntimeError("this step is broken")

    target = {"quran": (quran_store, "load_local"), "seeds": (generation, "load_seeds"), "demo": (demo, "ensure_demo")}
    monkeypatch.setattr(*target[broken], fail)
    with caplog.at_level(logging.ERROR):
        app = create_app({"DATABASE_URL": database})
    # The steps after the broken one still ran, and the pages answer.
    expected = [f"{name} failed" if name == broken else name for name in ("quran", "seeds", "demo")]
    assert steps == expected
    assert "start-up step failed" in caplog.text
    client = app.test_client()
    assert client.get("/healthz").status_code == 200
    assert client.get("/").status_code == 200


def test_a_failed_step_leaves_nothing_half_written(settings_env, database, steps, monkeypatch):
    def half(session):
        session.add(Meta(key="half-written", value="x"))
        session.flush()
        raise RuntimeError("stopped half-way")

    monkeypatch.setattr(generation, "load_seeds", half)
    create_app({"DATABASE_URL": database})
    with db.session_scope() as s:
        assert s.get(Meta, "half-written") is None


def test_the_worker_starts_only_when_switched_on(settings_env, database, steps):
    create_app({"DATABASE_URL": database})
    assert "worker" not in steps
    settings_env(START_WORKER="1")
    create_app({"DATABASE_URL": database})
    assert steps[-1] == "worker"
    # The switch in the app's own configuration wins over the environment.
    del steps[:]
    create_app({"DATABASE_URL": database, "START_WORKER": False})
    assert "worker" not in steps


@pytest.mark.parametrize("value, on", [("", True), ("1", True), ("true", True), ("0", False), ("false", False), ("off", False), ("no", False)])
def test_the_start_worker_setting(settings_env, value, on):
    settings_env(START_WORKER=value)
    assert get_settings().start_worker is on


def test_a_worker_that_cannot_start_does_not_stop_the_app(settings_env, database, steps, monkeypatch, caplog):
    def no_thread(app):
        raise RuntimeError("cannot start a thread")

    monkeypatch.setattr(generation, "start_worker", no_thread)
    with caplog.at_level(logging.ERROR):
        app = create_app({"DATABASE_URL": database, "START_WORKER": True})
    assert "the background worker did not start" in caplog.text
    assert app.test_client().get("/healthz").status_code == 200


def test_under_testing_no_step_runs_and_no_worker_starts(settings_env, steps):
    settings_env(START_WORKER="1", DEMO_PIN=DEMO_PIN)
    create_app({"TESTING": True, "DATABASE_URL": "sqlite:///:memory:", "SECRET_KEY": "test"})
    assert steps == []


def test_each_step_can_be_switched_off(settings_env, database, steps):
    create_app({"DATABASE_URL": database, "LOAD_QURAN": False, "LOAD_DEMO": False})
    assert steps == ["seeds"]


# -- /healthz ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "dialect, shown", [("sqlite", "sqlite"), ("postgresql", "postgresql"), ("mysql", "other")]
)
def test_healthz_names_the_kind_of_database_and_nothing_else(client, monkeypatch, dialect, shown):
    class Engine:
        url = "postgresql+psycopg://someone:a-password@db.example.org:5432/primer"

    Engine.dialect = type("Dialect", (), {"name": dialect})()
    monkeypatch.setattr(db, "get_engine", lambda: Engine)
    answer = client.get("/healthz")
    assert answer.get_json() == {"ok": True, "database": shown}
    for piece in ("someone", "a-password", "example.org", "5432", "psycopg"):
        assert piece not in answer.get_data(as_text=True)


# -- every setting is written down ------------------------------------------------------

REPO = Path(app_module.__file__).resolve().parents[1]
#: Variables the host sets by itself. They are not settings and are not in ".env.example".
HOST_SET = {"PORT", "REPLIT_DEPLOYMENT", "PYTEST_CURRENT_TEST"}
#: The values ".env.example" may carry: defaults that are safe to publish. Everything else is empty.
EXAMPLE_VALUES = {
    "QF_ENV": "production",
    "LLM_MODEL": config.DEFAULT_MODEL,
    "BASE_URL": "http://localhost:5000",
    "START_WORKER": "1",
}


@pytest.fixture()
def names_read(monkeypatch):
    """The name of every environment variable ``get_settings()`` reads, noted as it reads them."""
    read: set[str] = set()
    real = config._env

    def noting(name: str, default: str = "") -> str:
        read.add(name)
        return real(name, default)

    monkeypatch.setattr(config, "_env", noting)
    reset_settings()
    get_settings()
    # Once more with every name seen so far left empty, so that a name read
    # only when another one is missing ("this key, or else that key") is seen too.
    for name in sorted(read):
        monkeypatch.setenv(name, "")
    reset_settings()
    get_settings()
    yield read
    monkeypatch.undo()
    reset_settings()


def example_settings() -> dict[str, str]:
    """The NAME=value lines of ".env.example"."""
    found = {}
    for line in (REPO / ".env.example").read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([A-Z][A-Z0-9_]*)=(.*)", line)
        if match:
            found[match.group(1)] = match.group(2)
    return found


def test_env_example_lists_every_setting_the_app_reads(names_read):
    assert {"PRIMER_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY", "TRUSTED_PROXY_HOPS", "DEMO_PIN",
            "START_WORKER", "SETUP_CODE", "DATABASE_URL"} <= names_read
    listed = set(example_settings())
    assert names_read <= listed, f"missing from .env.example: {sorted(names_read - listed)}"
    assert listed <= names_read, f"in .env.example but never read: {sorted(listed - names_read)}"


def test_env_example_holds_no_real_value():
    for name, value in example_settings().items():
        assert value == EXAMPLE_VALUES.get(name, ""), f"{name} has a value in .env.example"


def test_the_readme_table_lists_every_setting_the_app_reads(names_read):
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    rows = set(re.findall(r"^\| `([A-Z][A-Z0-9_]*)` \|", readme, flags=re.MULTILINE))
    assert names_read <= rows, f"missing from the README's settings table: {sorted(names_read - rows)}"


def test_settings_are_read_in_one_place():
    """Nothing in the app reads the environment behind ``config.py``'s back.

    The only other names are ones the host sets by itself (the port, Replit's
    "this is the published app" flag, pytest's own marker).
    """
    by_name = re.compile(
        r"""os\.environ\.get\(\s*["']([A-Z0-9_]+)["']|os\.environ\[\s*["']([A-Z0-9_]+)["']"""
        r"""|os\.getenv\(\s*["']([A-Z0-9_]+)["']|["']([A-Z0-9_]+)["'] in os\.environ"""
    )
    files = sorted((REPO / "app").rglob("*.py")) + [REPO / "main.py"]
    assert len(files) > 20
    for path in files:
        source = path.read_text(encoding="utf-8")
        uses = len(re.findall(r"os\.environ|os\.getenv|\bgetenv\(", source))
        if path == REPO / "app" / "config.py":
            assert uses == 1  # the one reader, ``_env``
            continue
        names = {name for groups in by_name.findall(source) for name in groups if name}
        assert uses == len(by_name.findall(source)), f"{path.name} reads the environment by a name not written out"
        assert names <= HOST_SET, f"{path.name} reads {sorted(names - HOST_SET)}: read it in app/config.py"


def test_an_empty_example_file_gives_a_working_local_setup(monkeypatch):
    """Copied as it is, ".env.example" means: no keys, a local database, no proxy trusted."""
    try:
        for name, value in example_settings().items():
            monkeypatch.setenv(name, value)
        reset_settings()
        settings = get_settings()
        assert not settings.is_production and settings.proxy_hops == 0
        assert settings.trusted_proxy_hops is None
        assert settings.anthropic_api_key == "" and settings.database_url == ""
        assert settings.start_worker is True and settings.qf_env == "production"
    finally:
        monkeypatch.undo()
        reset_settings()


def test_the_apps_own_key_name_wins_over_the_shared_one(monkeypatch):
    try:
        monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up-key-of-another-tool")
        monkeypatch.setenv("PRIMER_ANTHROPIC_API_KEY", "made-up-key-of-this-app")
        reset_settings()
        assert get_settings().anthropic_api_key == "made-up-key-of-this-app"
        monkeypatch.setenv("PRIMER_ANTHROPIC_API_KEY", "")
        reset_settings()
        assert get_settings().anthropic_api_key == "made-up-key-of-another-tool"
    finally:
        monkeypatch.undo()
        reset_settings()


# -- the session secret --------------------------------------------------------------


def test_without_secret_key_every_start_shares_one_secret_kept_in_the_database(settings_env, database, steps):
    first = create_app({"DATABASE_URL": database}).config["SECRET_KEY"]
    second = create_app({"DATABASE_URL": database}).config["SECRET_KEY"]
    assert first == second and len(first) >= 32
    with db.session_scope() as s:
        assert s.get(Meta, "session_secret").value == first


def test_a_lead_stays_signed_in_across_a_restart_without_secret_key(settings_env, database, steps):
    from helpers_lead import make_mosque, sign_in

    app = create_app({"DATABASE_URL": database})
    with app.app_context():
        make_mosque(db.session, "test-masjid", night=1)
    client = app.test_client()
    assert sign_in(client, "test-masjid").status_code == 303
    cookie = client.get_cookie("session")
    assert cookie is not None

    restarted = create_app({"DATABASE_URL": database}).test_client()
    restarted.set_cookie("session", cookie.value)
    assert restarted.get("/m/test-masjid/edit").status_code == 200


def test_secret_key_from_the_settings_is_used_and_nothing_is_stored(settings_env, database, steps):
    settings_env(SECRET_KEY="a-made-up-secret-for-this-test")
    app = create_app({"DATABASE_URL": database})
    assert app.config["SECRET_KEY"] == "a-made-up-secret-for-this-test"
    with db.session_scope() as s:
        assert s.get(Meta, "session_secret") is None


def test_a_database_that_cannot_keep_the_secret_still_gets_one(settings_env, database, steps, monkeypatch, caplog):
    def down():
        raise OperationalError("select", {}, Exception("database is down"))

    monkeypatch.setattr(db, "session_scope", down)
    with caplog.at_level(logging.WARNING):
        secret = app_module._shared_secret()
    assert len(secret) >= 32
    assert "lasts only until this process restarts" in caplog.text


# -- several processes at once (Postgres) ---------------------------------------------


class _FakeConnection:
    def __init__(self, answers):
        self.answers = list(answers)
        self.asked: list[str] = []
        self.closed = False

    def execute(self, statement, params=None):
        sql = str(statement)
        self.asked.append(sql)
        connection = self

        class _Result:
            def scalar(self):
                if "pg_try_advisory_lock" in sql:
                    return connection.answers.pop(0) if connection.answers else False
                return True

        return _Result()

    def commit(self):
        pass

    def invalidate(self):
        pass

    def close(self):
        self.closed = True


class _FakeEngine:
    def __init__(self, name, answers=()):
        self.dialect = type("Dialect", (), {"name": name})()
        self.connection = _FakeConnection(answers)

    def connect(self):
        return self.connection


def test_on_postgres_start_up_waits_for_the_lock_and_gives_it_back(monkeypatch):
    monkeypatch.setattr(app_module.time, "sleep", lambda seconds: None)
    engine = _FakeEngine("postgresql", answers=[False, False, True])  # another process holds it twice
    inside = []
    with app_module._one_process_at_a_time(engine):
        inside.append(list(engine.connection.asked))
    asked = engine.connection.asked
    assert sum("pg_try_advisory_lock" in sql for sql in inside[0]) == 3
    assert "pg_advisory_unlock" in asked[-1]
    assert engine.connection.closed


def test_a_lock_that_never_comes_does_not_hold_the_app_back(monkeypatch, caplog):
    monkeypatch.setattr(app_module.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(app_module, "_LOCK_WAIT_SECONDS", 0.0)
    engine = _FakeEngine("postgresql", answers=[False])
    ran = []
    with caplog.at_level(logging.WARNING):
        with app_module._one_process_at_a_time(engine):
            ran.append("steps")
    assert ran == ["steps"]
    assert "going ahead without waiting" in caplog.text
    # It never held the lock, so it must not release somebody else's.
    assert not any("pg_advisory_unlock" in sql for sql in engine.connection.asked)
    assert engine.connection.closed


def test_other_databases_need_no_lock():
    engine = _FakeEngine("sqlite")
    with app_module._one_process_at_a_time(engine):
        pass
    assert engine.connection.asked == []


def test_the_tables_are_tried_again_when_the_database_is_not_answering_yet(monkeypatch):
    monkeypatch.setattr(app_module.time, "sleep", lambda seconds: None)
    tries = []

    def create_all():
        tries.append(1)
        if len(tries) < 3:
            raise OperationalError("create table", {}, Exception("the database is starting up"))

    monkeypatch.setattr(db, "create_all", create_all)
    app_module._create_tables()
    assert len(tries) == 3

    def never():
        tries.append(1)
        raise OperationalError("create table", {}, Exception("the database is down"))

    del tries[:]
    monkeypatch.setattr(db, "create_all", never)
    with pytest.raises(OperationalError):
        app_module._create_tables()
    assert len(tries) == app_module._TABLE_TRIES


# -- a database made before a column was added ---------------------------------------------
#
# ``create_all()`` makes missing tables and never alters one that exists. The
# start column of ``override`` (10 Dec 2026) is therefore added by the app
# itself when an older database lacks it.


def _columns(table: str) -> list[str]:
    return [column["name"] for column in inspect(db.get_engine()).get_columns(table)]


def test_a_database_made_before_the_start_column_gains_it_at_the_next_start(
    settings_env, database, steps
):
    from helpers_lead import make_mosque, sign_in

    app = create_app({"DATABASE_URL": database})
    with app.app_context():
        mosque = make_mosque(db.session, "test-masjid", night=3)
        schedule.set_tonight_end(db.session, mosque, "3:50")
        db.session.remove()
    # Put the table back the way an older database has it: no start at all.
    with db.get_engine().begin() as connection:
        connection.execute(text('ALTER TABLE "override" DROP COLUMN start_key'))
    assert _columns("override") == ["id", "mosque_id", "night", "end_key"]

    restarted = create_app({"DATABASE_URL": database})
    assert _columns("override") == ["id", "mosque_id", "night", "end_key", "start_key"]
    with restarted.app_context():
        # The row saved before is still there and starts as planned.
        row = db.session.scalars(select(Override)).one()
        assert (row.night, row.end_key, row.start_key) == (3, "3:50", None)
        mosque = db.session.scalars(select(Mosque)).one()
        tonight = schedule.get_schedule(db.session, mosque).tonight_night
        assert (tonight.from_key, tonight.to_key) == ("2:253", "3:50")
        # And a start can be saved from now on.
        schedule.set_tonight_range(db.session, mosque, "3:10", "3:60")
        row = db.session.scalars(select(Override)).one()
        assert (row.start_key, row.end_key) == ("3:10", "3:60")
        db.session.remove()
    client = restarted.test_client()
    assert sign_in(client, "test-masjid").status_code == 303
    assert client.get("/m/test-masjid/edit").status_code == 200
    assert client.get("/m/test-masjid/tonight").status_code == 200


def test_a_database_that_has_every_column_is_not_altered(settings_env, database, steps):
    create_app({"DATABASE_URL": database})
    seen: list[str] = []

    def on_execute(conn, cursor, statement, parameters, context, executemany):
        seen.append(statement)

    engine = db.get_engine()
    event.listen(engine, "before_cursor_execute", on_execute)
    try:
        db.create_all()  # what every later start does
    finally:
        event.remove(engine, "before_cursor_execute", on_execute)
    assert seen and not [statement for statement in seen if "ALTER" in statement.upper()]


def test_only_columns_that_may_be_empty_are_added_to_an_old_database():
    """A column that must hold a value cannot be added to rows that already exist."""
    assert models.ADDED_COLUMNS == (
        ("override", "start_key"),
        ("verse", "text_hafs"),
        ("verse", "text_indopak"),
        ("verse", "indopak_words"),
    )
    for table, column in models.ADDED_COLUMNS:
        assert models.Base.metadata.tables[table].c[column].nullable

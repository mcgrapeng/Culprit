"""Async SQLAlchemy engine + session helpers."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator, Callable

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.infrastructure.config.settings import get_settings
from app.infrastructure.logging import get_logger
from app.infrastructure.persistence.models.orm import Base

log = get_logger("db")

_engine = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None

# Schema migrations, applied in order and tracked by SQLite's `user_version`.
#
# `Base.metadata.create_all` only creates MISSING tables — it never changes a
# table that already exists. So a new column on an existing table needs this
# list, or the running database keeps the old shape and every query that
# mentions the new column fails with "no such column".
#
# Each entry is (version, table, column, column DDL). The column is added only
# when it is missing, so the list is safe to run against a fresh database too.
#
# v4: a provider carries its model's context window (`context_window`, token).
# 0 means "not set" — auto-detected from the model catalog at request time.
_MIGRATIONS: tuple[tuple[int, str, str, str], ...] = (
    # v1: favorites belong to a user (see the Favorite entity's `owner`).
    (1, "favorites", "owner", "TEXT NOT NULL DEFAULT ''"),
    (4, "ai_providers", "context_window", "INTEGER NOT NULL DEFAULT 0"),
)

# Statements that cannot be expressed as "add a column if missing".
#
# v2: a favorite is unique per (owner, resource, cluster, namespace, name).
#
# `CREATE UNIQUE INDEX` fails if the table already holds duplicates, so the
# dedupe has to come first. It keeps the OLDEST row of each group (`MIN(id)`) —
# that is the one the UI has been showing (the frontend's `syncFavorite` takes
# the first match), so nothing the reader can see changes.
#
# Every statement is idempotent: `DELETE ... WHERE id NOT IN (SELECT MIN(id)...)`
# is a no-op once there are no duplicates, and `CREATE UNIQUE INDEX IF NOT
# EXISTS` is a no-op once the index exists. That matters because the app runs
# the whole list on every start.
#
# v3: drop the permission system's tables. Culprit has no roles and no users —
# what a caller may read is decided by the cluster (kubeconfig / Teleport role),
# never by a table here. The code that read them was removed in `ca6b851f`
# ("refactor(auth): drop the permission system"), but `DROP TABLE` is not
# something a refactor does, so every database created before that commit still
# carries `roles` (with three built-in rows naming permission codes like
# `roles.manage` / `users.manage`) and `app_users`. Anyone auditing the schema
# of an existing deployment reads those tables as a permission system that
# contradicts the product's stated position. `DROP ... IF EXISTS` is a no-op on
# a fresh database, so this runs safely on every start.
_STATEMENT_MIGRATIONS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        2,
        (
            # Keep the oldest row per (owner, resource, cluster, namespace, name).
            """
            DELETE FROM favorites
            WHERE id NOT IN (
                SELECT MIN(id) FROM favorites
                GROUP BY owner, resource_type, cluster, namespace, name
            )
            """,
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_favorites_owner_resource
            ON favorites (owner, resource_type, cluster, namespace, name)
            """,
        ),
    ),
    (
        3,
        (
            "DROP TABLE IF EXISTS roles",
            "DROP TABLE IF EXISTS app_users",
        ),
    ),
)


def _apply_migrations(conn) -> None:
    """Run every pending migration, **in version order**.

    The two lists used to be walked one after the other, which only worked
    while every column migration had a lower version than every statement
    migration. The moment a column migration is newer than a statement
    migration (v4 column vs v2/v3 statements), the first loop stamps
    `user_version = 4` and then the second loop walks v2 and v3 again — its
    `PRAGMA user_version = 2` moves the version BACKWARDS, so on the next
    start all of them run a second time. Merging into one ordered pass is
    what keeps "applied once" true.
    """
    current = conn.execute(text("PRAGMA user_version")).scalar_one()
    steps: list[tuple[int, Callable[[], None]]] = []
    for version, table, column, ddl in _MIGRATIONS:
        steps.append((version, _column_step(conn, table, column, ddl)))
    for version, statements in _STATEMENT_MIGRATIONS:
        steps.append((version, _statement_step(conn, statements)))
    for version, step in sorted(steps, key=lambda item: item[0]):
        if version <= current:
            continue
        step()
        conn.execute(text(f"PRAGMA user_version = {version}"))


def _column_step(conn, table: str, column: str, ddl: str):
    """Add `column` when the table exists and the column is missing.

    A table that does not exist yet is skipped, not created: on a fresh
    database `create_all` has already built it with every column, and on a
    database predating the feature the table simply may not exist (the
    provider table arrived long after favorites — a v1 database has no
    `ai_providers`). `ALTER TABLE` on a missing table raises, and that
    would make the app refuse to start on an old install.
    """
    def run() -> None:
        tables = {
            row[0] for row in conn.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'table'")
            )
        }
        if table not in tables:
            return
        columns = {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})"))}
        if column not in columns:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
    return run


def _statement_step(conn, statements: tuple[str, ...]):
    """Run a batch of idempotent SQL statements."""
    def run() -> None:
        for statement in statements:
            conn.execute(text(statement))
    return run


def _ensure_sqlite_dir(url: str) -> None:
    """Create the directory a file-backed SQLite database lives in.

    Nothing else creates it: `backend/data/` is gitignored, so a fresh clone
    does not have it, and `create_async_engine` does not mkdir either — the
    first connection fails with `unable to open database file` and the whole
    app refuses to start. That is the documented quick start failing on a
    clean checkout, so it is created here rather than left to the operator.

    Only the file-backed form is touched. `:memory:` and non-SQLite URLs have
    no directory to make, and a URL we cannot parse must not turn into a
    startup error.
    """
    if not url.startswith("sqlite"):
        return
    # `sqlite+aiosqlite:///./data/app.db` → database is `./data/app.db`.
    # Three slashes is a relative path, four is absolute; both leave the path
    # in the part after the last `/` separator of the `///` marker.
    _, _, path = url.partition("///")
    path = path.split("?", 1)[0]
    if not path or path == ":memory:":
        return
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:  # noqa: PERF203 — read-only volume, wrong owner
        # Let the engine's own connection attempt report it: the message the
        # operator gets from SQLAlchemy names the file, which this cannot.
        log.warning("db.mkdir_failed", path=path, error=str(e))


def get_engine():
    global _engine, _sessionmaker
    if _engine is None:
        settings = get_settings()
        _ensure_sqlite_dir(settings.database_url)
        is_sqlite = settings.database_url.startswith("sqlite")
        _engine = create_async_engine(
            settings.database_url, echo=False, future=True,
            # SQLite: wait for a concurrent writer instead of failing instantly
            # with "database is locked" (AI provider saves + favorites writes
            # can overlap).
            connect_args={"timeout": 10} if is_sqlite else {},
        )
        if is_sqlite:
            @event.listens_for(_engine.sync_engine, "connect")
            def _sqlite_pragmas(dbapi_conn, _conn_record):
                cur = dbapi_conn.cursor()
                try:
                    # WAL lets readers proceed while a writer commits (the
                    # SSE log follow reads don't block favorite/provider saves).
                    cur.execute("PRAGMA journal_mode=WAL")
                    cur.execute("PRAGMA busy_timeout=5000")
                    cur.execute("PRAGMA synchronous=NORMAL")
                finally:
                    cur.close()
        _sessionmaker = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def _lock_down_data_files(db_path: str | None) -> None:
    """Keep the database readable by its owner only.

    It holds the AI provider's `api_key` in the clear (only the API response
    is masked). SQLite creates the file with the process umask — 0644 on a
    normal umask — so every account on the host, every backup and every copied
    `data/` directory could read it. The per-session kubeconfig directories
    are already created 0700.
    """
    if not db_path or db_path == ":memory:":
        return
    path = Path(db_path)
    if not path.exists():
        return
    for target, mode in ((path, 0o600), (path.parent, 0o700)):
        try:
            os.chmod(target, mode)
        except OSError:
            # A read-only or foreign-owned file is not worth refusing to
            # start over; the operator has to hear about it, though.
            log.warning("db.chmod_failed", path=str(target))


async def init_db() -> None:
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # create_all only creates missing tables; the migration list is what
        # brings an EXISTING table up to the current shape.
        await conn.run_sync(_apply_migrations)
    _lock_down_data_files(engine.url.database)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    if _sessionmaker is None:
        get_engine()
    async with _sessionmaker() as session:  # type: ignore[misc]
        yield session


@asynccontextmanager
async def session_scope():
    """A session for startup/shutdown work (outside the request DI).

    `get_session` is the request-scoped dependency; this one is for code that
    runs around the application.
    """
    if _sessionmaker is None:
        get_engine()
    async with _sessionmaker() as session:  # type: ignore[misc]
        yield session

"""Schema migrations: `create_all` never changes a table that already exists.

The favorites table gained an `owner` column after it had already shipped.
On a database created before that, `create_all` does nothing at all — the
table exists, so it is left alone — and every query that mentions the new
column fails with "no such column: owner". The migration list is what closes
that gap.
"""
from __future__ import annotations

from sqlalchemy import create_engine, text

from app.infrastructure.persistence.db import _apply_migrations

# The shape the favorites table had before the owner column existed.
OLD_FAVORITES = (
    "CREATE TABLE favorites ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "resource_type VARCHAR(32) NOT NULL, "
    "name VARCHAR(255) NOT NULL, "
    "namespace VARCHAR(255) NOT NULL, "
    "cluster VARCHAR(255) NOT NULL, "
    "note VARCHAR(512) NOT NULL, "
    "created_at DATETIME)"
)


def _engine_with_old_favorites(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text(OLD_FAVORITES))
    return engine


def test_the_owner_column_is_added_to_an_existing_table(tmp_path):
    engine = _engine_with_old_favorites(tmp_path)

    with engine.begin() as conn:
        _apply_migrations(conn)
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(favorites)"))}
        version = conn.execute(text("PRAGMA user_version")).scalar_one()

    assert "owner" in columns
    assert version == 4  # v1 owner, v2 unique index, v3 drop roles/app_users, v4 context_window


def test_the_migration_is_idempotent(tmp_path):
    """Running it twice must not raise — the app applies it on every start."""
    engine = _engine_with_old_favorites(tmp_path)

    with engine.begin() as conn:
        _apply_migrations(conn)
        _apply_migrations(conn)
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(favorites)"))}

    assert "owner" in columns


def test_existing_rows_survive_the_migration(tmp_path):
    engine = _engine_with_old_favorites(tmp_path)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO favorites (resource_type, name, namespace, cluster, note)"
                " VALUES ('pod', 'p1', 'default', 'prod', '')"
            )
        )
        _apply_migrations(conn)
        rows = conn.execute(text("SELECT name, owner FROM favorites")).all()

    assert rows == [("p1", "")]


# ── v2: a favorite is unique per (owner, resource, cluster, namespace, name) ──


def _indexes(conn) -> dict[str, bool]:
    """index name -> whether it is UNIQUE.

    `PRAGMA index_list` yields (seq, name, unique, origin, partial) — the name
    is the SECOND column, not the first.
    """
    return {row[1]: bool(row[2]) for row in conn.execute(text("PRAGMA index_list(favorites)"))}


def test_v2_creates_the_unique_index(tmp_path):
    engine = _engine_with_old_favorites(tmp_path)

    with engine.begin() as conn:
        _apply_migrations(conn)
        indexes = _indexes(conn)

    assert indexes.get("uq_favorites_owner_resource") is True


def test_v2_keeps_the_oldest_duplicate_and_drops_the_rest(tmp_path):
    """`CREATE UNIQUE INDEX` fails outright if duplicates are still there, so
    the dedupe has to run first. It keeps `MIN(id)` — the row the UI has been
    showing (the frontend's `syncFavorite` takes the first match).

    v1 has to run first: the dedupe groups by `owner`, which only exists
    after v1.
    """
    engine = _engine_with_old_favorites(tmp_path)

    with engine.begin() as conn:
        # Bring the table to the v1 shape only (no unique index yet).
        conn.execute(
            text("ALTER TABLE favorites ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
        )
        conn.execute(text("PRAGMA user_version = 1"))

        for note in ("first", "second", "third"):
            conn.execute(
                text(
                    "INSERT INTO favorites"
                    " (resource_type, name, namespace, cluster, note, owner)"
                    " VALUES ('pod', 'p1', 'default', 'prod', :note, 'alice')"
                ),
                {"note": note},
            )
        # A different namespace is a different favorite — it must survive.
        conn.execute(
            text(
                "INSERT INTO favorites"
                " (resource_type, name, namespace, cluster, note, owner)"
                " VALUES ('pod', 'p1', 'kube-system', 'prod', 'other-ns', 'alice')"
            )
        )

        _apply_migrations(conn)
        rows = conn.execute(
            text("SELECT namespace, note FROM favorites ORDER BY id")
        ).all()

    assert rows == [("default", "first"), ("kube-system", "other-ns")]


def test_v2_stops_a_second_insert_of_the_same_favorite(tmp_path):
    """The point of the index: the database itself refuses the duplicate."""
    import pytest
    from sqlalchemy.exc import IntegrityError

    engine = _engine_with_old_favorites(tmp_path)
    with engine.begin() as conn:
        _apply_migrations(conn)
        conn.execute(
            text(
                "INSERT INTO favorites"
                " (resource_type, name, namespace, cluster, note, owner)"
                " VALUES ('pod', 'p1', 'default', 'prod', '', 'alice')"
            )
        )

    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO favorites"
                    " (resource_type, name, namespace, cluster, note, owner)"
                    " VALUES ('pod', 'p1', 'default', 'prod', '', 'alice')"
                )
            )


def test_v2_is_idempotent(tmp_path):
    """The app runs the whole list on every start."""
    engine = _engine_with_old_favorites(tmp_path)

    with engine.begin() as conn:
        _apply_migrations(conn)
        _apply_migrations(conn)
        _apply_migrations(conn)
        assert _indexes(conn).get("uq_favorites_owner_resource") is True


# ── v3: the permission system's tables are gone ───────────────────────────
#
# Culprit has no roles and no users: what a caller may read is decided by the
# cluster (kubeconfig / Teleport role). The code that read these tables was
# removed in `ca6b851f`, but `DROP TABLE` is not something a refactor does —
# so every database created before that commit still carries them, and an
# auditor reading the schema sees a permission system that contradicts the
# product's stated position.

_LEGACY_PERMISSION_TABLES = (
    "CREATE TABLE roles (id INTEGER PRIMARY KEY, name VARCHAR(64), "
    "description TEXT, permissions TEXT, builtin BOOLEAN, created_at DATETIME)",
    "CREATE TABLE app_users (id INTEGER PRIMARY KEY, username VARCHAR(64), "
    "disabled BOOLEAN)",
)


def _tables(conn) -> set[str]:
    return {
        row[0] for row in conn.execute(
            text("SELECT name FROM sqlite_master WHERE type = 'table'")
        )
    }


def test_v3_drops_the_legacy_permission_tables(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as conn:
        conn.execute(text(OLD_FAVORITES))
        for ddl in _LEGACY_PERMISSION_TABLES:
            conn.execute(text(ddl))
        conn.execute(
            text(
                "INSERT INTO roles (name, description, permissions, builtin)"
                " VALUES ('admin', 'all', '[\"roles.manage\",\"users.manage\"]', 1)"
            )
        )
        conn.execute(text("PRAGMA user_version = 2"))

    with engine.begin() as conn:
        _apply_migrations(conn)
        tables = _tables(conn)
        version = conn.execute(text("PRAGMA user_version")).scalar_one()

    assert "roles" not in tables
    assert "app_users" not in tables
    # v4 (the provider's context_window) is the newest migration, so the
    # version climbs past 3 once the list is applied.
    assert version == 4
    # The tables this product actually owns survive.
    assert "favorites" in tables


def test_v3_is_a_noop_on_a_fresh_database(tmp_path):
    """A database that never had the permission system must not gain or lose
    anything — and must not fail, because the app runs the list on every start."""
    engine = create_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    with engine.begin() as conn:
        conn.execute(text(OLD_FAVORITES))

    with engine.begin() as conn:
        _apply_migrations(conn)
        tables = _tables(conn)

    assert "roles" not in tables
    assert "app_users" not in tables
    assert "favorites" in tables


def test_v3_is_idempotent(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'twice.db'}")
    with engine.begin() as conn:
        conn.execute(text(OLD_FAVORITES))
        for ddl in _LEGACY_PERMISSION_TABLES:
            conn.execute(text(ddl))

    with engine.begin() as conn:
        _apply_migrations(conn)
        _apply_migrations(conn)
        tables = _tables(conn)

    assert "roles" not in tables
    assert "app_users" not in tables


# ── v4: a provider carries its model's context window ────────────────────────
#
# `ai_providers` shipped before the window existed. `create_all` never adds a
# column to an existing table, so an old install would fail every provider
# query with "no such column: context_window".

OLD_AI_PROVIDERS = (
    "CREATE TABLE ai_providers ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "name VARCHAR(128) NOT NULL, "
    "provider VARCHAR(32) NOT NULL, "
    "model VARCHAR(128) NOT NULL, "
    "api_key VARCHAR(512) NOT NULL, "
    "api_base VARCHAR(255), "
    "temperature FLOAT NOT NULL, "
    "max_tokens INTEGER NOT NULL, "
    "is_default BOOLEAN NOT NULL, "
    "enabled BOOLEAN NOT NULL, "
    "extra_json VARCHAR(1024), "
    "created_at DATETIME)"
)


def test_v4_adds_the_context_window_column_and_keeps_existing_rows(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'providers-4.db'}")
    with engine.begin() as conn:
        conn.execute(text(OLD_FAVORITES))
        conn.execute(text(OLD_AI_PROVIDERS))
        conn.execute(text(
            "INSERT INTO ai_providers (name, provider, model, api_key,"
            " temperature, max_tokens, is_default, enabled)"
            " VALUES ('OpenAI', 'openai', 'gpt-4o-mini', 'k', 0.2, 1024, 1, 1)"
        ))
        conn.execute(text("PRAGMA user_version = 3"))

    with engine.begin() as conn:
        _apply_migrations(conn)
        columns = {row[1] for row in conn.execute(
            text("PRAGMA table_info(ai_providers)"))}
        rows = conn.execute(
            text("SELECT name, context_window FROM ai_providers")).all()
        version = conn.execute(text("PRAGMA user_version")).scalar_one()

    assert "context_window" in columns
    # Existing rows read 0 = "not set" (auto-detect) rather than NULL.
    assert rows == [("OpenAI", 0)]
    assert version == 4


def test_v4_is_skipped_when_the_provider_table_does_not_exist(tmp_path):
    """A v1-era database has favorites only — the migration must not raise."""
    engine = _engine_with_old_favorites(tmp_path)

    with engine.begin() as conn:
        _apply_migrations(conn)
        version = conn.execute(text("PRAGMA user_version")).scalar_one()

    assert version == 4
